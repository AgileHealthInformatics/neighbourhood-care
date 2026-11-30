"""Client for the terminology service, used by the SPR, the neighbourhood application
and the metadata catalogue.

Every operation returns a TerminologyResult that keeps two questions apart:

* did the operation complete (status: SUCCESS, UNAVAILABLE, TIMEOUT, INVALID_RESPONSE,
  VERSION_MISMATCH, STALE_CACHE, UNSUPPORTED), and
* if it did, what did the terminology say (value: a mapping, a validity result, a
  subsumption outcome, a classification).

The absence of semantic evidence is never represented as evidence of semantic absence:
a service that cannot be reached has not established that a code is invalid, that a
mapping does not exist or that two concepts are unrelated.

Results are cached as resilience evidence, keyed by operation, parameters and the
terminology release they were obtained under. A cached result is used only when the live
operation fails, only if it comes from the release the client last saw live, and only
within the maximum age set for that operation. There is no universal expiry: the policy is
per operation and configurable (TERMINOLOGY_CACHE_MAX_AGE_<OPERATION>, in seconds).

When TERMINOLOGY_BASE_URL is set (as in Docker Compose) every call goes over HTTP.
Otherwise the operations run in-process, so the code and tests work without the service.
"""
from __future__ import annotations

import os
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import Any, Callable, Optional

import httpx

from . import engine
from .content import BASE, SNOMED

BASE_URL = os.getenv("TERMINOLOGY_BASE_URL", "").rstrip("/")
TIMEOUT = float(os.getenv("TERMINOLOGY_TIMEOUT", "2.0"))
ACCEPTED_RELEASES = {r for r in os.getenv("TERMINOLOGY_ACCEPTED_RELEASES", "").split(",") if r}
# After a timeout or connection failure, fail fast for this many seconds (still using compatible cached evidence)
# so that a page or summary does not wait on every operation in turn. 0 disables.
CIRCUIT_SECONDS = float(os.getenv("TERMINOLOGY_CIRCUIT_SECONDS", "5"))

SUCCESS, UNAVAILABLE, TIMEOUT_, INVALID, VERSION_MISMATCH, STALE, UNSUPPORTED = (
    "SUCCESS", "UNAVAILABLE", "TIMEOUT", "INVALID_RESPONSE", "VERSION_MISMATCH", "STALE_CACHE", "UNSUPPORTED")
STATUS_MEANING = {
    SUCCESS: "The terminology operation completed successfully",
    UNAVAILABLE: "The terminology service could not be reached",
    TIMEOUT_: "The operation did not complete within its permitted time",
    INVALID: "The response could not be interpreted reliably",
    VERSION_MISMATCH: "The available terminology evidence relates to an unsuitable version",
    STALE: "A previous result exists but has exceeded its permitted age",
    UNSUPPORTED: "The requested operation, resource or version is not supported",
}
OPERATIONS = ("translate", "subsumes", "validate", "classify", "read", "expand")
_DEFAULT_MAX_AGE = {"translate": 1800, "subsumes": 1800, "validate": 3600, "classify": 1800, "read": 3600, "expand": 3600}


def _max_age_from_env(op: str) -> int:
    return int(os.getenv(f"TERMINOLOGY_CACHE_MAX_AGE_{op.upper()}", os.getenv("TERMINOLOGY_CACHE_MAX_AGE",
                                                                             _DEFAULT_MAX_AGE[op])))


MAX_AGE = {op: _max_age_from_env(op) for op in OPERATIONS}


@dataclass
class TerminologyResult:
    operation: str
    status: str
    value: Any = None
    code_system: str = ""
    code_system_version: Optional[str] = None
    concept_map: Optional[str] = None
    concept_map_version: Optional[str] = None
    release: Optional[str] = None
    source: str = "live"  # live, cache or in-process
    evaluated_at: datetime = field(default_factory=lambda: datetime.now().replace(microsecond=0))
    cache_age_seconds: Optional[int] = None
    expires_at: Optional[datetime] = None
    error_code: Optional[str] = None
    message: Optional[str] = None

    @property
    def ok(self) -> bool:
        """The operation completed (live, in-process or from compatible cached evidence)."""
        return self.status == SUCCESS

    @property
    def cached(self) -> bool:
        return self.source == "cache"

    def to_dict(self) -> dict:
        d = asdict(self)
        for k in ("evaluated_at", "expires_at"):
            d[k] = d[k].isoformat() if d[k] else None
        return d


_client: Optional[httpx.Client] = None
_lock = threading.Lock()
_CACHE: dict[tuple, dict] = {}  # (key, release) -> entry
STATE: dict = {"known_release": None, "last_live_ok": None, "last_failure": None, "last_failure_status": None,
               "circuit_open_until": None}


def set_client(client: Optional[httpx.Client]) -> None:
    global _client
    _client = client
    clear_cache()
    STATE.update(known_release=None, last_live_ok=None, last_failure=None, last_failure_status=None,
                 circuit_open_until=None)


def remote() -> bool:
    return bool(BASE_URL) or _client is not None


def _http() -> httpx.Client:
    global _client
    if _client is None:
        _client = httpx.Client(base_url=BASE_URL, timeout=TIMEOUT)
    return _client


def _params(body: dict) -> dict:
    """Flatten a FHIR Parameters resource into a dict (repeated names become lists)."""
    out: dict = {}
    for p in body.get("parameter", []):
        name = p["name"]
        if "part" in p:
            val = {q["name"]: next((v for k, v in q.items() if k.startswith("value")), None) for q in p["part"]}
        else:
            val = next((v for k, v in p.items() if k.startswith("value")), None)
        if name in ("match", "parent", "child"):
            out.setdefault(name, []).append(val)
        else:
            out[name] = val
    return out


# --------------------------------------------------------------------------- cache

def _now() -> datetime:
    return datetime.now().replace(microsecond=0)


def _store(key: tuple, res: TerminologyResult) -> None:
    with _lock:
        _CACHE[(key, res.release)] = {"value": res.value, "obtained_at": res.evaluated_at, "release": res.release,
                                      "code_system_version": res.code_system_version,
                                      "concept_map_version": res.concept_map_version}


def _fallback(op: str, key: tuple, status: str, error: str, base: dict) -> TerminologyResult:
    """Live operation failed: use compatible cached evidence if the policy allows, otherwise report the failure."""
    STATE.update(last_failure=_now(), last_failure_status=status)
    release = STATE["known_release"]
    with _lock:
        entry = _CACHE.get((key, release)) if release else None
        others = [e for (k, _), e in _CACHE.items() if k == key]
    if entry is None:
        if others:
            latest = max(others, key=lambda e: e["obtained_at"])
            return TerminologyResult(op, VERSION_MISMATCH, None, release=latest["release"], source="cache",
                                     error_code=status, message=f"Only evidence from release {latest['release']} is "
                                     f"held; the current release is {release or 'unknown'}. Live operation: {error}", **base)
        return TerminologyResult(op, status, None, error_code=status, message=error, **base)
    age = int((_now() - entry["obtained_at"]).total_seconds())
    expires = entry["obtained_at"] + timedelta(seconds=MAX_AGE[op])
    common = dict(release=entry["release"], source="cache", cache_age_seconds=age, expires_at=expires, error_code=status,
                  code_system_version=entry["code_system_version"], concept_map_version=entry["concept_map_version"], **base)
    if age > MAX_AGE[op]:
        return TerminologyResult(op, STALE, entry["value"], message=f"Cached evidence is {age}s old, beyond the {MAX_AGE[op]}s "
                                 f"permitted for {op}. It may be displayed but cannot authorise a new operation. "
                                 f"Live operation: {error}", **common)
    return TerminologyResult(op, SUCCESS, entry["value"], message=f"From cached evidence ({age}s old, release "
                             f"{entry['release']}). Live operation: {error}", **common)


def cache_stats() -> dict:
    with _lock:
        entries = list(_CACHE.items())
    now = _now()
    by_op: dict[str, int] = {}
    stale = 0
    for (key, _), e in entries:
        by_op[key[0]] = by_op.get(key[0], 0) + 1
        stale += (now - e["obtained_at"]).total_seconds() > MAX_AGE[key[0]]
    return {"entries": len(entries), "by_operation": by_op, "stale": stale, "max_age_seconds": dict(MAX_AGE),
            "releases": sorted({e["release"] or "" for _, e in entries}), **{k: (v.isoformat() if isinstance(v, datetime)
                                                                                  else v) for k, v in STATE.items()}}


def clear_cache() -> None:
    with _lock:
        _CACHE.clear()


def set_max_age(op: str, seconds: int) -> None:
    for o in (OPERATIONS if op == "all" else (op,)):
        MAX_AGE[o] = int(seconds)


def reset_policy() -> None:
    MAX_AGE.update({op: _max_age_from_env(op) for op in OPERATIONS})


# --------------------------------------------------------------------------- live call

def _call(op: str, key: tuple, path: str, params: dict, parse: Callable[[int, dict], Any],
          in_process: Callable[[], Any], base: dict, version: Callable[[dict, Any], dict] = lambda b, v: {}) -> TerminologyResult:
    if not remote():
        value = in_process()
        from . import content as T
        return TerminologyResult(op, SUCCESS, value, release=T.RELEASE, source="in-process", **base)
    until = STATE["circuit_open_until"]
    if until and _now() < until:
        return _fallback(op, key, STATE["last_failure_status"] or UNAVAILABLE,
                         f"not attempted: the service failed within the last {CIRCUIT_SECONDS:g}s", base)
    try:
        r = _http().get(path, params=params)
    except httpx.TimeoutException as exc:
        _open_circuit()
        return _fallback(op, key, TIMEOUT_, f"timed out ({exc.__class__.__name__})", base)
    except httpx.HTTPError as exc:
        _open_circuit()
        return _fallback(op, key, UNAVAILABLE, f"service not reachable ({exc.__class__.__name__})", base)
    if r.status_code >= 500:
        return _fallback(op, key, UNAVAILABLE, f"HTTP {r.status_code}", base)
    release = r.headers.get("x-terminology-release")
    try:
        body = r.json()
        if not isinstance(body, dict) or "resourceType" not in body:
            raise ValueError("not a FHIR resource")
    except ValueError as exc:
        return _fallback(op, key, INVALID, f"response rejected: {exc}", base)
    if ACCEPTED_RELEASES and release not in ACCEPTED_RELEASES:
        return _fallback(op, key, VERSION_MISMATCH, f"service offers release {release}, accepted: "
                                                    f"{', '.join(sorted(ACCEPTED_RELEASES))}", base)
    try:
        value = parse(r.status_code, body)
    except _Unsupported as exc:
        return TerminologyResult(op, UNSUPPORTED, None, release=release, message=str(exc), **base)
    except (ValueError, KeyError, TypeError) as exc:
        return _fallback(op, key, INVALID, f"response rejected: {exc}", base)
    res = TerminologyResult(op, SUCCESS, value, release=release, source="live", **{**base, **version(body, value)})
    STATE.update(known_release=release, last_live_ok=res.evaluated_at)
    _store(key, res)
    return res


def _open_circuit() -> None:
    if CIRCUIT_SECONDS > 0:
        STATE["circuit_open_until"] = _now() + timedelta(seconds=CIRCUIT_SECONDS)


def close_circuit() -> None:
    STATE["circuit_open_until"] = None


class _Unsupported(Exception):
    pass


def _require_parameters(body: dict) -> dict:
    if body.get("resourceType") != "Parameters":
        raise ValueError(f"expected Parameters, got {body.get('resourceType')}")
    return _params(body)


# --------------------------------------------------------------------------- operations

def translate(system: str, code: str, target: str = SNOMED, url: str = "") -> TerminologyResult:
    """$translate. value = {"result": bool, "match": [...], "message": str}."""
    def parse(status, body):
        if status != 200:
            raise _Unsupported(f"$translate returned HTTP {status}")
        p = _require_parameters(body)
        if "result" not in p:
            raise ValueError("no result parameter")
        matches = [{"equivalence": m.get("equivalence"), "concept": m.get("concept"), "source": m.get("source"),
                    "comment": m.get("comment", "")} for m in p.get("match", [])]
        return {"result": bool(p.get("result")), "match": matches, "message": p.get("message", ""),
                "conceptMapVersion": p.get("conceptMapVersion", "")}

    def ip():
        return engine.translate(system, code, target, url)
    base = {"code_system": system, "concept_map": url or None}
    res = _call("translate", ("translate", system, code, target, url), "/fhir/ConceptMap/$translate",
                {"system": system, "code": code, "targetsystem": target, **({"url": url} if url else {})}, parse, ip, base,
                version=lambda b, v: {"concept_map_version": v.get("conceptMapVersion") or None})
    if res.source == "in-process" and res.value:
        res.concept_map_version = res.value.get("conceptMapVersion") or None
    return res


def subsumes(code_a: str, code_b: str, system: str = SNOMED) -> TerminologyResult:
    """$subsumes. value = equivalent | subsumes | subsumed-by | not-subsumed, or None if the service established
    that a code is not known (the relationship cannot be determined)."""
    def parse(status, body):
        if status == 400:
            return None
        if status != 200:
            raise _Unsupported(f"$subsumes returned HTTP {status}")
        outcome = _require_parameters(body).get("outcome")
        if outcome not in ("equivalent", "subsumes", "subsumed-by", "not-subsumed"):
            raise ValueError(f"unexpected outcome {outcome!r}")
        return outcome

    def ip():
        try:
            return engine.subsumes(system, code_a, code_b)
        except KeyError:
            return None
    return _call("subsumes", ("subsumes", system, code_a, code_b), "/fhir/CodeSystem/$subsumes",
                 {"system": system, "codeA": code_a, "codeB": code_b}, parse, ip, {"code_system": system})


def validate_code(system: str, code: str, url: str = "") -> TerminologyResult:
    """$validate-code. value = {"result": bool, "display": str|None, "message": str}."""
    def parse(status, body):
        if status == 404:
            raise _Unsupported(f"Value set {url} is not known to the service")
        if status != 200:
            raise _Unsupported(f"$validate-code returned HTTP {status}")
        p = _require_parameters(body)
        if "result" not in p:
            raise ValueError("no result parameter")
        return {"result": bool(p["result"]), "display": p.get("display"), "message": p.get("message", "")}

    def ip():
        return engine.validate_code(system, code, url or None)
    return _call("validate", ("validate", system, str(code), url),
                 "/fhir/ValueSet/$validate-code" if url else "/fhir/CodeSystem/$validate-code",
                 {"system": system, "code": code, **({"url": url} if url else {})}, parse, ip, {"code_system": system})


def classify(code: str) -> TerminologyResult:
    """Priority condition group by value set membership. value = the group, "Other" only when every membership
    check completed and none matched, or None when membership could not be established."""
    from .content import CONDITION_GROUP_VALUESETS
    worst: Optional[TerminologyResult] = None
    used_cache = False
    for group, vs_id in CONDITION_GROUP_VALUESETS:
        r = validate_code(SNOMED, code, f"{BASE}/ValueSet/{vs_id}")
        if not r.ok:
            worst = worst or r
            continue
        used_cache = used_cache or r.cached
        if r.value["result"] and worst is None:
            return TerminologyResult("classify", SUCCESS, group, code_system=SNOMED, release=r.release,
                                     source="cache" if used_cache else r.source, cache_age_seconds=r.cache_age_seconds)
    if worst is not None:
        return TerminologyResult("classify", worst.status, None, code_system=SNOMED, release=worst.release,
                                 source=worst.source, error_code=worst.error_code,
                                 message=f"Membership of the priority condition groups could not be established: "
                                         f"{worst.message}. No default category has been assigned.")
    return TerminologyResult("classify", SUCCESS, "Other", code_system=SNOMED, release=STATE["known_release"],
                             source="cache" if used_cache else ("in-process" if not remote() else "live"))


def read(kind: str, rid: str) -> TerminologyResult:
    """Read a terminology resource. value = the resource, or None if the service established it does not exist."""
    def parse(status, body):
        if status == 404:
            return None
        if status != 200:
            raise _Unsupported(f"read returned HTTP {status}")
        if body.get("resourceType") != kind:
            raise ValueError(f"expected {kind}, got {body.get('resourceType')}")
        return body
    return _call("read", ("read", kind, rid), f"/fhir/{kind}/{rid}", {}, parse, lambda: engine.by_id(kind, rid), {},
                 version=lambda b, v: {"code_system_version": (v or {}).get("version")})


def expand_total(url: str) -> TerminologyResult:
    """Number of codes in a value set expansion. A failed expansion is never reported as an empty value set."""
    def parse(status, body):
        if status == 404:
            raise _Unsupported(f"Value set {url} is not known to the service")
        if status != 200 or body.get("resourceType") != "ValueSet":
            raise ValueError("not a ValueSet expansion")
        return int(body["expansion"]["total"])
    return _call("expand", ("expand", url), "/fhir/ValueSet/$expand", {"url": url}, parse,
                 lambda: engine.expand(url)["expansion"]["total"], {})


# --------------------------------------------------------------------------- operating state

def probe() -> dict:
    """Distinguish infrastructure health, content availability, operation availability and version.
    Returns {"state": AVAILABLE|DEGRADED|UNAVAILABLE|IN_PROCESS, ...}."""
    if not remote():
        from . import content as T
        return {"state": "IN_PROCESS", "release": T.RELEASE, "detail": "Terminology operations run in-process."}
    out: dict = {"health": False, "release": None, "operations": {}, "detail": ""}
    close_circuit()
    try:
        h = _http().get("/healthz")
        out["health"] = h.status_code == 200
        s = _http().get("/status")
        if s.status_code == 200:
            st = s.json()
            out["release"] = st.get("release")
            out["operations"] = st.get("operations", {})
            out["versions"] = st.get("versions", {})
    except httpx.HTTPError as exc:
        out.update(state="UNAVAILABLE", detail=f"Not reachable ({exc.__class__.__name__}).")
        return out
    except ValueError:
        out.update(state="DEGRADED", detail="Status response could not be interpreted.")
        return out
    check = translate("http://hl7.org/fhir/sid/icd-10", "I10", SNOMED, f"{BASE}/ConceptMap/icd10-to-snomed")
    out["operation_check"] = check.status if check.source == "live" else f"{check.status} (cache)"
    faulty = [op for op, st in out["operations"].items() if st != "normal"]
    if not out["health"]:
        out.update(state="UNAVAILABLE", detail="Health check failed.")
    elif check.source != "live" or faulty:
        out.update(state="DEGRADED", detail=("Running, but operations are failing: " + ", ".join(faulty)) if faulty
                   else f"Running, but a live operation failed ({check.error_code}).")
    else:
        out.update(state="AVAILABLE", detail=f"Running, content release {out['release']}, operations responding.")
    if ACCEPTED_RELEASES and out.get("release") not in ACCEPTED_RELEASES:
        out.update(state="DEGRADED", detail=f"Release {out['release']} is not accepted by this client.")
    return out
