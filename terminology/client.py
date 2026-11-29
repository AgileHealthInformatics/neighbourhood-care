"""Client for the terminology service, used by the SPR, the neighbourhood application
and the metadata catalogue.

When TERMINOLOGY_BASE_URL is set (as in Docker Compose) every call goes over HTTP to
the terminology service. Otherwise the same operations run in-process, so the code
and tests work without the service running.
"""
from __future__ import annotations

import os
from functools import lru_cache
from typing import Optional

import httpx

from . import engine
from .content import BASE, SNOMED

BASE_URL = os.getenv("TERMINOLOGY_BASE_URL", "").rstrip("/")
_client: Optional[httpx.Client] = None


def set_client(client: Optional[httpx.Client]) -> None:
    global _client
    _client = client
    clear_cache()


def remote() -> bool:
    return bool(BASE_URL) or _client is not None


def _http() -> httpx.Client:
    global _client
    if _client is None:
        _client = httpx.Client(base_url=BASE_URL, timeout=4.0)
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


@lru_cache(maxsize=4096)
def translate(system: str, code: str, target: str = SNOMED, url: str = "") -> dict:
    if not remote():
        return engine.translate(system, code, target, url)
    r = _http().get("/fhir/ConceptMap/$translate", params={"system": system, "code": code, "targetsystem": target,
                                                            **({"url": url} if url else {})})
    p = _params(r.json())
    matches = []
    for m in p.get("match", []):
        concept = m.get("concept")
        matches.append({"equivalence": m.get("equivalence"), "concept": concept, "source": m.get("source"),
                        "comment": m.get("comment", "")})
    return {"result": bool(p.get("result")), "match": matches, "message": p.get("message", "")}


@lru_cache(maxsize=4096)
def subsumes(code_a: str, code_b: str, system: str = SNOMED) -> str:
    if not remote():
        try:
            return engine.subsumes(system, code_a, code_b)
        except KeyError:
            return "not-subsumed"
    r = _http().get("/fhir/CodeSystem/$subsumes", params={"system": system, "codeA": code_a, "codeB": code_b})
    return _params(r.json()).get("outcome", "not-subsumed") if r.status_code == 200 else "not-subsumed"


@lru_cache(maxsize=4096)
def validate_code(system: str, code: str, url: str = "") -> dict:
    if not remote():
        return engine.validate_code(system, code, url or None)
    r = _http().get("/fhir/ValueSet/$validate-code" if url else "/fhir/CodeSystem/$validate-code",
                    params={"system": system, "code": code, **({"url": url} if url else {})})
    p = _params(r.json())
    return {"result": bool(p.get("result")), "display": p.get("display"), "message": p.get("message", "")}


@lru_cache(maxsize=4096)
def classify(code: str) -> str:
    from .content import CONDITION_GROUP_VALUESETS
    for group, vs_id in CONDITION_GROUP_VALUESETS:
        if validate_code(SNOMED, code, f"{BASE}/ValueSet/{vs_id}")["result"]:
            return group
    return "Other"


def read(kind: str, rid: str) -> Optional[dict]:
    if not remote():
        return engine.by_id(kind, rid)
    r = _http().get(f"/fhir/{kind}/{rid}")
    return r.json() if r.status_code == 200 else None


def expand_total(url: str) -> int:
    if not remote():
        return engine.expand(url)["expansion"]["total"]
    r = _http().get("/fhir/ValueSet/$expand", params={"url": url})
    return r.json().get("expansion", {}).get("total", 0) if r.status_code == 200 else 0


def clear_cache() -> None:
    for f in (translate, subsumes, validate_code, classify):
        f.cache_clear()
