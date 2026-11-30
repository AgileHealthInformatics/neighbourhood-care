"""Conformance engine: tests the registry against what the systems actually hold.

A catalogue that only documents drifts away from reality. This module keeps the
registry honest by checking it against the live implementations:

* schema coverage: every column in the neighbourhood database is either bound to a
  registered data element or recognised as structural; bindings to columns that do
  not exist are reported;
* value domain conformance: values held in each binding are tested against the
  registered value domain (permissible values, NHS number Modulus 11, SNOMED CT
  Verhoeff, LOINC Mod 10, ICD-10 and postcode formats, dates);
* FHIR path checks: the same for the neighbourhood FHIR export, the care plan the
  application publishes, and the SPR summary;
* fitness for purpose: each decision context's requirements are assessed with explicit outcomes (PASS, FAIL,
  UNKNOWN, NOT ASSESSED, NOT APPLICABLE, STALE, UNAVAILABLE, ASSESSMENT ERROR) and combined into a
  non-compensatory decision status by decision_engine.

Every check runs in isolation: a failure to assess terminology-dependent bindings does not stop the catalogue
examining the neighbourhood database or reporting known defects, and a source that cannot be reached is reported
as unavailable, never as empty.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Optional

from sqlalchemy import create_engine, inspect, select
from sqlalchemy.orm import Session

from . import assurance, assurance_content as AC
from . import content as C
from . import decision_engine as D
from .model import FIDELITY

# --------------------------------------------------------------------------- check digits and formats

_D = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5], [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
      [3, 4, 0, 1, 2, 8, 9, 5, 6, 7], [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
      [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3], [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
      [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]]
_P = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
      [8, 9, 1, 6, 0, 4, 3, 5, 2, 7], [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
      [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8]]


def verhoeff_ok(s: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(s)):
        c = _D[c][_P[i % 8][int(ch)]]
    return c == 0


def sctid_ok(v: Any) -> bool:
    s = str(v)
    return s.isdigit() and 6 <= len(s) <= 18 and verhoeff_ok(s)


def loinc_ok(v: Any) -> bool:
    m = re.fullmatch(r"(\d{1,7})-(\d)", str(v))
    if not m:
        return False
    base, chk = m.groups()
    odd = base[::-1][0::2][::-1]
    even = base[::-1][1::2][::-1]
    digits = even + str(int(odd) * 2)
    return (10 - sum(int(x) for x in digits) % 10) % 10 == int(chk)


def nhs_ok(v: Any) -> bool:
    from app.services import is_valid_nhs_number
    return is_valid_nhs_number(str(v))


_POSTCODE = re.compile(r"^[A-Z]{1,2}[0-9][A-Z0-9]? ?[0-9][A-Z]{2}$")
_ICD10 = re.compile(r"^[A-Z][0-9]{2}(\.[0-9A-Z]{1,4})?$")


def _known(system: str, code: str) -> Optional[bool]:
    """Ask the terminology service whether the code exists in the code system. None when that could not be
    established: an unavailable service has not shown that a code is invalid."""
    from terminology import client as terminology
    r = terminology.validate_code(system, str(code))
    return bool(r.value["result"]) if r.ok else None


def _both(syntax: bool, known: Optional[bool]) -> Optional[bool]:
    if not syntax:
        return False
    return known


def conforms(vd, value) -> Optional[bool]:
    """True, False, or None when conformance depends on a terminology operation that could not be completed."""
    if value is None or value == "":
        return True  # completeness is measured separately
    if vd.enumerated:
        v = str(value).lower() if isinstance(value, bool) else str(value)
        return v in {p[0] for p in vd.permissible}
    chk = vd.check
    if chk == "nhs":
        return nhs_ok(value)
    if chk == "sctid":
        return _both(sctid_ok(value), _known(vd.code_system, value) if sctid_ok(value) else False)
    if chk == "loinc":
        return _both(loinc_ok(value), _known(vd.code_system, value) if loinc_ok(value) else False)
    if chk == "icd10":
        ok = bool(_ICD10.match(str(value)))
        return _both(ok, _known(vd.code_system, value) if ok else False)
    if chk == "postcode":
        return bool(_POSTCODE.match(str(value)))
    if chk == "date":
        if isinstance(value, date):
            return True
        try:
            date.fromisoformat(str(value)[:10])
            return len(str(value)) in (10, 19, 25) or "T" in str(value)
        except ValueError:
            return False
    if chk == "datetime":
        if isinstance(value, datetime):
            return True
        try:
            datetime.fromisoformat(str(value))
            return True
        except ValueError:
            return False
    if chk == "int":
        return isinstance(value, int) and not isinstance(value, bool) and value >= 0
    if chk == "decimal":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if vd.datatype == "String" and "300" in vd.representation:
        return len(str(value)) <= 300
    return True


# --------------------------------------------------------------------------- FHIR path resolution

def _split(path: str) -> list[str]:
    parts, depth, cur = [], 0, ""
    for ch in path:
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
        if ch == "." and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    return parts


def resolve(resource: dict, path: str) -> list:
    """Resolve a simple FHIR path (dotted names, optional [key=value] filter) to leaf values."""
    cur: list = [resource]
    for seg in _split(path):
        m = re.fullmatch(r"(\w+)(?:\[(\w+)=(.+)\])?", seg)
        if not m:
            return []
        name, fk, fv = m.groups()
        nxt = []
        for c in cur:
            if isinstance(c, dict) and name in c:
                vals = c[name] if isinstance(c[name], list) else [c[name]]
                if fk:
                    vals = [x for x in vals if isinstance(x, dict) and x.get(fk) == fv]
                nxt.extend(vals)
        cur = nxt
    return cur


# --------------------------------------------------------------------------- results

@dataclass
class BindingResult:
    de: str
    impl: str
    path: str
    fidelity: str
    bid: str = ""
    exists: Optional[bool] = None
    population: int = 0
    populated: int = 0
    nonconforming: int = 0
    unverifiable: int = 0  # values whose conformance depended on an operation that could not complete
    examples: list = field(default_factory=list)
    checked_against: str = ""
    note: str = ""
    error: str = ""
    source_unavailable: bool = False

    @property
    def completeness(self) -> Optional[float]:
        return round(100 * self.populated / self.population, 1) if self.population else None

    @property
    def status(self) -> str:
        if self.error:
            return "assessment error"
        if self.source_unavailable:
            return "source unavailable"
        if self.exists is False:
            return "missing"
        if self.nonconforming:
            return "nonconforming"
        if self.unverifiable:
            return "validity not established"
        if self.population == 0 and self.exists is not None:
            return "no data"
        return "ok" if self.exists is not None else "not checked"


@dataclass
class RequirementResult:
    context: str
    requirement: str
    text: str
    threshold: Optional[float]
    numerator: int = 0
    denominator: int = 0
    unknown: int = 0
    note: str = ""
    outcome: str = D.NOT_ASSESSED
    criticality: str = "mandatory"
    scope: str = ""
    method: str = "quantitative"
    comparator: str = "min"
    mitigation: str = ""
    detail: str = ""
    services: list = field(default_factory=list)
    service_states: dict = field(default_factory=dict)
    evidence: list = field(default_factory=list)
    assessed_on: str = ""

    @property
    def value(self) -> Optional[float]:
        """Unrounded measurement used for the threshold comparison."""
        return 100 * self.numerator / self.denominator if self.denominator else None

    @property
    def pct(self) -> Optional[float]:
        """Rounded, for presentation only."""
        return round(self.value, 1) if self.value is not None else None

    @property
    def met(self) -> Optional[bool]:
        return True if self.outcome == D.PASS else False if self.outcome == D.FAIL else None


@dataclass
class Report:
    run_at: datetime
    source: str
    bindings: list[BindingResult]
    schema: dict
    requirements: list[RequirementResult]
    issues: list[dict]
    counts: dict
    decisions: list[dict] = field(default_factory=list)
    services: dict = field(default_factory=dict)
    label: str = ""
    errors: list[str] = field(default_factory=list)
    history_id: Optional[int] = None


class Unavailable(Exception):
    """A dependency needed for this assessment could not be used."""


@dataclass
class Measure:
    passes: int
    total: int
    note: str = ""
    unknown: int = 0
    cause: str = D.UNKNOWN
    direct: Optional[str] = None  # an outcome set directly (evidence-based requirements)


# --------------------------------------------------------------------------- data access

TECHNICAL = {"created_at", "created_by_id", "updated_by_id"}


def _ncc_session() -> tuple[Session, str, Any]:
    """Live neighbourhood database if configured, otherwise the synthetic population in memory."""
    from app import models as m  # noqa: F401  (registers tables)
    from app.db import Base
    url = os.getenv("CATALOGUE_NCC_DATABASE_URL") or os.getenv("DATABASE_URL")
    if url:
        engine = create_engine(url, pool_pre_ping=True)
        return Session(engine), "Live neighbourhood database", engine
    from app.seed import seed
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    s = Session(engine)
    seed(s)
    return s, "Synthetic population (in-memory, not the live database)", engine


def _events_default() -> Optional[list[dict]]:
    """The event service's log. [] means configured and empty; None means not configured or not reachable."""
    url = os.getenv("EVENTS_BASE_URL", "").rstrip("/")
    if not url:
        return None
    import httpx
    try:
        r = httpx.get(f"{url}/events", params={"limit": 500}, timeout=5.0)
        r.raise_for_status()
        body = r.json()
        return body if isinstance(body, list) else None
    except Exception:
        return None


EVENTS_SOURCE = _events_default  # replaced in tests


def _spr_records() -> dict:
    from spr.data import SRC, build_store
    from spr.main import annotate_condition
    store = build_store()
    for rec in store.values():
        gp = {c["code"]["coding"][0]["code"] for c in rec["Condition"] if c["meta"]["source"] == SRC + "gp-connect"}
        rec["Condition"] = [annotate_condition(c, gp) for c in rec["Condition"]]
    return store


def _http_state(env: str, path: str = "/healthz") -> dict:
    url = os.getenv(env, "").rstrip("/")
    if not url:
        return {"state": "NOT CONFIGURED", "detail": f"{env} not set"}
    import httpx
    try:
        r = httpx.get(url + path, timeout=3.0)
        return {"state": "AVAILABLE" if r.status_code == 200 else "DEGRADED", "detail": f"HTTP {r.status_code}"}
    except Exception as exc:
        return {"state": "UNAVAILABLE", "detail": exc.__class__.__name__}


def service_states(db_ok: bool, db_detail: str) -> dict:
    from terminology import client as terminology
    term = terminology.probe()
    return {
        "DB": {"state": "AVAILABLE" if db_ok else "UNAVAILABLE", "detail": db_detail},
        "SPR": {**_http_state("SPR_BASE_URL"), "note": "SPR measures use the SPR's base synthetic content, annotated "
                                                       "through the terminology service"},
        "TERM": {"state": term.get("state"), "detail": term.get("detail", ""), "release": term.get("release"),
                 "operation_check": term.get("operation_check")},
        "EVENTS": _http_state("EVENTS_BASE_URL"),
        "PDS": {"state": "NOT CONNECTED", "detail": "The proof of concept does not use the Personal Demographics Service"},
    }


# --------------------------------------------------------------------------- run

def _check_binding(e, b, vds, ctx) -> BindingResult:
    vd_id = e.vd if b.vd is None else b.vd
    vd = vds.get(vd_id) if vd_id else None
    check_vd = vd if (vd and b.fidelity not in ("text",)) else None
    r = BindingResult(e.id, b.impl, b.path, b.fidelity, bid=b.id, checked_against=check_vd.id if check_vd else "")

    def judge(values):
        outcomes = [(v, conforms(check_vd, v)) for v in values] if check_vd else []
        bad = [v for v, ok in outcomes if ok is False]
        r.unverifiable = sum(1 for _, ok in outcomes if ok is None)
        r.nonconforming, r.examples = len(bad), sorted({str(v) for v in bad})[:6]
        if r.unverifiable:
            r.note = (r.note + " " if r.note else "") + f"{r.unverifiable} value(s) could not be validated: the terminology " \
                                                         "service did not complete the check. Validity is not established."

    if b.impl == "NCC-DB":
        t, _, c = b.path.partition(".")
        r.exists = (t, c) in ctx["model_cols"] and (t, c) in ctx["db_cols"]
        if r.exists:
            values = [row[0] for row in ctx["session"].execute(select(ctx["tables"][t].c[c]))]
            r.population = len(values)
            r.populated = sum(1 for v in values if v not in (None, ""))
            judge(values)
    elif b.impl in ctx["fhir_res"]:
        rtype, _, sub = b.path.partition(".")
        pool = ctx["fhir_res"][b.impl]
        pool = pool if rtype == "*" else [x for x in pool if x.get("resourceType") == rtype]
        r.exists = True
        r.population = len(pool)
        vals_all = []
        for res in pool:
            vals = resolve(res, sub)
            if vals:
                r.populated += 1
            vals_all += [v for v in vals if not isinstance(v, (dict, list))]
        judge(vals_all)
        if r.population and not r.populated:
            r.note = "Path never populated."
    elif b.impl == "TERM":
        from terminology import client as terminology
        kind, _, rid = b.path.partition("/")
        res = terminology.read(kind, rid)
        if not res.ok:
            r.source_unavailable = True
            r.note = f"Terminology resource could not be retrieved ({res.status}). Its existence is not established."
        else:
            r.exists = res.value is not None
            if res.value:
                v = res.value
                if kind == "ValueSet":
                    t = terminology.expand_total(v["url"])
                    size = t.value if t.ok else None
                else:
                    size = v.get("count") if kind == "CodeSystem" else sum(len(g["element"]) for g in v.get("group", []))
                r.population = r.populated = size or 0
                r.note = (f"{v.get('title', rid)} version {v.get('version', '')}: "
                          + (f"{size} {'codes' if kind != 'ConceptMap' else 'source codes mapped'}." if size is not None
                             else "expansion could not be retrieved, so its size is unknown (not zero)."))
    elif b.impl == "EVENTS":
        events = ctx["events"]
        if events is None:
            r.source_unavailable = True
            r.note = "The event service log could not be retrieved, or the service is not configured. Unavailable, not empty."
        else:
            r.exists = True
            r.population = len(events)
            vals_all = []
            for evt in events:
                vals = resolve(evt, b.path)
                if vals:
                    r.populated += 1
                vals_all += [v for v in vals if not isinstance(v, (dict, list))]
            judge(vals_all)
            if not events:
                r.note = "The event service is available and holds no events yet."
    else:
        r.note = "Not machine-checked (derivation or request header)."
    return r


def run(label: str = "", record: bool = True) -> Report:
    from app import models as m
    from app.db import Base
    from app.fhir import patient_bundle
    from app.services import care_plan_state, is_complex
    from app.spr_client import care_plan_resource

    vds = {v.id: v for v in C.VALUE_DOMAINS}
    errors: list[str] = []
    session, source, engine = _ncc_session()
    try:
        try:
            patients = list(session.scalars(select(m.Patient)))
            db_ok, db_detail = True, source
        except Exception as exc:
            patients, db_ok, db_detail = [], False, f"{exc.__class__.__name__}"
            errors.append(f"Neighbourhood database unavailable: {exc.__class__.__name__}")
        services = service_states(db_ok, db_detail)
        try:
            spr = _spr_records()
        except Exception as exc:
            spr = {}
            errors.append(f"SPR content could not be assembled: {exc.__class__.__name__}: {exc}")

        fhir_res: dict[str, list[dict]] = {"NCC-FHIR": [], "NCC-SPR": [], "SPR": []}
        for p in patients:
            try:
                fhir_res["NCC-FHIR"] += [e["resource"] for e in patient_bundle(p, "http://ncc.local")["entry"]]
                if p.care_plan:
                    fhir_res["NCC-SPR"].append(care_plan_resource(p))
            except Exception as exc:
                errors.append(f"FHIR export failed for patient {p.id}: {exc.__class__.__name__}")
        for rec in spr.values():
            for items in rec.values():
                fhir_res["SPR"] += items
        try:
            events = EVENTS_SOURCE()
        except Exception:
            events = None

        # Schema coverage
        model_cols = {(t.name, c.name) for t in Base.metadata.sorted_tables for c in t.columns}
        db_cols = set()
        try:
            insp = inspect(engine)
            for t in insp.get_table_names():
                for c in insp.get_columns(t):
                    db_cols.add((t, c["name"]))
        except Exception as exc:
            errors.append(f"Schema inspection failed: {exc.__class__.__name__}")
        db_cols = {k for k in db_cols if not k[0].startswith("catalogue_")}
        bound = {}
        for e in C.DATA_ELEMENTS:
            for b in e.bindings:
                if b.impl == "NCC-DB":
                    t, _, c = b.path.partition(".")
                    bound[(t, c)] = e.id
        structural = {k for k in model_cols if k not in bound and (k[1] == "id" or k[1].endswith("_id") or k[1] in TECHNICAL)}
        undocumented = sorted(k for k in model_cols if k not in bound and k not in structural)
        orphans = sorted(k for k in bound if k not in model_cols)
        schema = {
            "columns": len(model_cols), "bound": len([k for k in bound if k in model_cols]), "structural": len(structural),
            "undocumented": undocumented, "orphan_bindings": [(t, c, bound[(t, c)]) for t, c in orphans],
            "model_not_in_db": sorted(model_cols - db_cols) if db_cols else [],
            "db_not_in_model": sorted(db_cols - model_cols),
        }
        documentable = schema["columns"] - schema["structural"]
        schema["coverage"] = round(100 * schema["bound"] / documentable, 1) if documentable else 100.0

        # Binding checks, each isolated
        ctx = {"session": session, "model_cols": model_cols, "db_cols": db_cols,
               "tables": {t.name: t for t in Base.metadata.sorted_tables}, "fhir_res": fhir_res, "events": events}
        results: list[BindingResult] = []
        for e in C.DATA_ELEMENTS:
            for b in e.bindings:
                try:
                    results.append(_check_binding(e, b, vds, ctx))
                except Exception as exc:
                    session.rollback()
                    results.append(BindingResult(e.id, b.impl, b.path, b.fidelity, bid=b.id,
                                                 error=f"{exc.__class__.__name__}: {exc}"[:200]))

        # Decision context requirements, each isolated, then non-compensatory decisions
        mctx = _Ctx(session=session, patients=patients, spr=spr, payloads=fhir_res["NCC-SPR"], is_complex=is_complex,
                    care_plan_state=care_plan_state, m=m, events=events, services=services)
        reqs, decisions = [], []
        for dc in C.DECISION_CONTEXTS:
            items = []
            for q in dc.requirements:
                rr = _assess(dc, q, mctx, services)
                reqs.append(rr)
                items.append(D.Assessed(q.id, q.criticality, rr.outcome, q.text, q.mitigation, rr.detail))
            d = D.decide(items)
            decisions.append({"id": dc.id, "name": dc.name, "status": d.status, "explanation": d.explanation,
                              "blocking": [i.id for i in d.blocking], "restrictions": d.restrictions,
                              "limitations": [i.id for i in d.limitations]})

        issues = derive_issues(results, schema, reqs, decisions)
        counts = {
            "elements": len(C.DATA_ELEMENTS), "concepts": len(C.DATA_ELEMENT_CONCEPTS),
            "value_domains": len(C.VALUE_DOMAINS), "value_maps": len(C.VALUE_MAPS),
            "contexts": len(C.DECISION_CONTEXTS), "bindings": len(results),
            "patients": len(patients), "spr_records": len(spr),
            "fhir_resources": {k: len(v) for k, v in fhir_res.items()},
            "events": len(events) if events is not None else None,
        }
        report = Report(datetime.now().replace(microsecond=0), source, results, schema, reqs, issues, counts,
                        decisions=decisions, services=services, label=label or _auto_label(services), errors=errors)
        if record:
            report.history_id = assurance.record_run(report)
        return report
    finally:
        session.close()
        engine.dispose()


def _auto_label(services: dict) -> str:
    term = services.get("TERM", {})
    bad = [k for k, v in services.items() if v.get("state") in ("UNAVAILABLE", "DEGRADED")]
    if bad:
        return "Degraded: " + ", ".join(bad) + " not fully available"
    return f"Normal operation (terminology release {term.get('release') or 'in-process'})"


def _assess(dc, q, mctx, services) -> RequirementResult:
    rr = RequirementResult(dc.id, q.id, q.text, q.threshold, criticality=q.criticality, scope=q.scope, method=q.method,
                           comparator=q.comparator, mitigation=q.mitigation, services=list(q.services))
    rr.service_states = {d: services.get(C.DEP[d].service, {}).get("state", "") for d in q.services if d in C.DEP}
    try:
        if q.method in ("qualitative",) or (not q.measure and (dc.id, q.id) in AC.QUALITATIVE):
            qa = AC.QUALITATIVE.get((dc.id, q.id))
            if not qa:
                rr.outcome, rr.detail = D.NOT_ASSESSED, "No assessment has been recorded."
                return rr
            rr.assessed_on, rr.evidence = qa["assessed_on"], qa["evidence"]
            age = (date.today() - date.fromisoformat(qa["assessed_on"])).days
            if q.max_evidence_age_days is not None and age > q.max_evidence_age_days:
                rr.outcome = D.STALE
                rr.detail = f"Last assessed {qa['assessed_on']} ({age} days ago), beyond the {q.max_evidence_age_days} days " \
                            f"permitted. Previous finding: {qa['finding']}"
            else:
                rr.outcome, rr.detail = qa["outcome"], qa["finding"]
            rr.note = rr.detail
            return rr
        if not q.measure:
            rr.outcome, rr.detail = D.NOT_ASSESSED, "No measure has been implemented."
            return rr
        mres: Measure = MEASURES[q.measure](mctx, q)
        rr.numerator, rr.denominator, rr.unknown, rr.note = mres.passes, mres.total, mres.unknown, mres.note
        if mres.direct:
            rr.outcome = mres.direct
        elif q.threshold is None:
            rr.outcome = D.NOT_ASSESSED
        else:
            rr.outcome = D.quantitative(mres.passes, mres.total, q.threshold, q.comparator, mres.unknown, mres.cause)
        rr.detail = _detail(rr, mres)
    except Unavailable as exc:
        rr.outcome, rr.detail = D.UNAVAILABLE, str(exc)
    except Exception as exc:  # isolated: one failed measure never stops the others
        mctx.session.rollback()
        rr.outcome, rr.detail = D.ERROR, f"{exc.__class__.__name__}: {exc}"[:200]
    return rr


def _detail(rr: RequirementResult, mres: Measure) -> str:
    if rr.outcome == D.NOT_APPLICABLE:
        return "No applicable records or instances: neither passed nor failed. " + mres.note
    parts = []
    if rr.denominator:
        parts.append(f"{rr.numerator} of {rr.denominator} ({rr.pct}%)")
        if rr.threshold is not None:
            parts[-1] += f" against {'at least' if rr.comparator == 'min' else 'at most'} {rr.threshold:g}%"
    if mres.unknown:
        parts.append(f"{mres.unknown} could not be assessed and are counted neither as passes nor failures")
    if mres.note:
        parts.append(mres.note)
    return ". ".join(parts) + ("." if parts and not parts[-1].endswith(".") else "")


@dataclass
class _Ctx:
    session: Session
    patients: list
    spr: dict
    payloads: list
    is_complex: Any
    care_plan_state: Any
    m: Any
    events: Optional[list] = None
    services: dict = field(default_factory=dict)


def _pct(items, pred, note="") -> Measure:
    items = list(items)
    return Measure(sum(1 for i in items if pred(i)), len(items), note)


def _agreed(c):
    return [p.care_plan for p in c.patients if p.care_plan and p.care_plan.status == "Agreed"]


def _spr_items(c, rtype):
    return [x for rec in c.spr.values() for x in rec.get(rtype, [])]


def _tri(items, judge, note="", cause=D.UNAVAILABLE) -> Measure:
    """judge returns True, False or None (could not be assessed)."""
    res = [judge(i) for i in items]
    return Measure(sum(1 for r in res if r is True), len(res), note, sum(1 for r in res if r is None), cause)


def _m_efi(c, q):
    return _pct(c.patients, lambda p: p.efi_category)


def _m_sctid(c, q):
    return _pct([x for p in c.patients for x in p.conditions], lambda x: sctid_ok(x.snomed_code),
                "Check digits only. Membership of the release is assessed separately.")


def _m_sct_member(c, q):
    codes = sorted({x.snomed_code for p in c.patients for x in p.conditions})
    known = {code: _known("http://snomed.info/sct", code) for code in codes}
    conds = [x for p in c.patients for x in p.conditions]
    return _tri(conds, lambda x: known[x.snomed_code], f"{len(codes)} distinct codes validated by the terminology service.")


def _m_admissions(c, q):
    cutoff = (date.today() - timedelta(days=365)).isoformat()
    people = [p for p in c.patients if p.nhs_number in c.spr]
    return _pct(people, lambda p: p.nel_admissions_12m == sum(
        1 for e in c.spr[p.nhs_number]["Encounter"] if e["period"]["start"] >= cutoff),
        "Compares the locally recorded count with SPR admissions in the last 365 days.")


def _recs(c):
    return list(c.session.scalars(select(c.m.ConditionReconciliation)))


def _m_recon_current(c, q):
    recs = [r for r in _recs(c) if r.status in ("Adopted", "Reassessment required")]
    return _pct(recs, lambda r: r.status == "Adopted", "Adopted diagnoses whose terminology-derived values are current.")


def _m_complex(c, q):
    def ok(p):
        try:
            c.is_complex(p)
            return all(x.category for x in p.conditions)
        except Exception:
            return False
    return _pct(c.patients, ok)


def _m_review(c, q):
    return _pct(_agreed(c), lambda cp: cp.review_date)


def _m_what_matters(c, q):
    return _pct(_agreed(c), lambda cp: (cp.what_matters or "").strip())


def _m_published(c, q):
    return _pct(_agreed(c), lambda cp: cp.spr_version, "Counts agreed plans with an SPR version recorded.")


def _m_mdt(c, q):
    cases = list(c.session.scalars(select(c.m.MDTCase).where(c.m.MDTCase.status == "Discussed")))
    return _pct(cases, lambda x: (x.outcome or "").strip())


def _m_mdt_actions(c, q):
    tasks = list(c.session.scalars(select(c.m.Task).where(c.m.Task.source == "MDT")))
    return _pct(tasks, lambda t: t.team_id is not None)


def _m_lead(c, q):
    return _pct([p for p in c.patients if c.is_complex(p)], lambda p: p.lead_practitioner_id)


def _m_consent(c, q):
    return _pct(c.patients, lambda p: p.consent_to_share is not None)


def _m_nhs(c, q):
    return _pct(c.patients, lambda p: nhs_ok(p.nhs_number))


def _mapping(cond):
    from spr.main import mapping_of
    return mapping_of(cond)


def _m_spr_national(c, q):
    """Native national coding and equivalent translation pass; approximate translation and unresolved codes do not;
    conditions whose translation could not be assessed are unknown."""
    tally = {"native": 0, "equivalent": 0, "approximate": 0, "unresolved": 0, "not assessed": 0}

    def judge(cond):
        coding = cond["code"]["coding"][0]
        tags = {t["code"] for t in cond["meta"].get("tag", [])}
        if coding["system"] == "http://snomed.info/sct":
            tally["native"] += 1
            return True
        if "translation-not-assessed" in tags:
            tally["not assessed"] += 1
            return None
        mp = _mapping(cond)
        if mp and mp.get("equivalence") == "equivalent":
            tally["equivalent"] += 1
            return True
        if mp:
            tally["approximate"] += 1
            return False
        tally["unresolved"] += 1
        return False
    m = _tri(_spr_items(c, "Condition"), judge)
    m.note = ", ".join(f"{k}: {v}" for k, v in tally.items())
    return m


def _m_spr_dup(c, q):
    """Completed negative duplicate assessments pass, as do GP-recorded conditions (no assessment needed). Possible
    duplicates and diagnoses with no national code fail. Unassessed diagnoses are unknown, never passes."""
    from spr.main import duplicate_of
    tally = {"GP record": 0, "none found": 0, "possible duplicate": 0, "no national code": 0, "unknown": 0}

    def judge(cond):
        d = duplicate_of(cond)
        if d is None:
            tally["GP record"] += 1
            return True
        if d == "none-found":
            tally["none found"] += 1
            return True
        if d == "possible-duplicate":
            tally["possible duplicate"] += 1
            return False
        if d == "not-assessable":
            tally["no national code"] += 1
            return False
        tally["unknown"] += 1
        return None
    m = _tri(_spr_items(c, "Condition"), judge)
    m.note = ", ".join(f"{k}: {v}" for k, v in tally.items())
    return m


def _m_mapping_assured(c, q):
    versions = assurance._versions_now()
    if any(v is None for v in versions.values()):
        raise Unavailable("The concept map versions in use cannot be established: the terminology service did not respond.")
    reviews = assurance.all_reviews()
    problems, stale = [], []
    for bid in q.bindings:
        ba = assurance.binding_assurance(bid, reviews, versions)
        if ba["invalidated"]:
            stale += [x for r in ba["invalidated"] for x in r["validity"]["broken"]]
        elif ba["verification"] != "supported":
            problems.append(f"{bid}: verification {ba['verification']}")
    if stale:
        return Measure(0, len(q.bindings), "Assurance evidence relates to earlier versions: " + "; ".join(stale), direct=D.STALE)
    if problems:
        return Measure(0, len(q.bindings), "; ".join(problems), direct=D.FAIL)
    return Measure(len(q.bindings), len(q.bindings), "Supported mapping verification for the versions in use: "
                   + ", ".join(f"{k.split('/')[1]} {v}" for k, v in versions.items()), direct=D.PASS)


def _m_adoptions(c, q):
    from app.reconciliation import POLICY_ID
    adopted = [r for r in _recs(c) if r.decided_at and r.status in ("Adopted", "Reassessment required")]

    def ok(r):
        return (r.decision_status == "Supported" or (r.decision_status == "Conditionally supported" and r.reviewer_note)) \
            and r.policy_version == POLICY_ID
    return _pct(adopted, ok, f"Adoptions checked against {POLICY_ID}.")


def _m_policy(c, q):
    import json
    from app import reconciliation
    from pathlib import Path
    registered = json.loads((Path(__file__).parent / "policies" / "NHC-DC-05-instance.json").read_text())
    same = reconciliation.POLICY["version"] == registered["version"] and \
        [(r["id"], r["criticality"]) for r in reconciliation.POLICY["requirements"]] == \
        [(r["id"], r["criticality"]) for r in registered["requirements"]]
    return Measure(int(same), 1, f"Application enforces {reconciliation.POLICY_ID}; registry holds version "
                   f"{registered['version']}.", direct=D.PASS if same else D.FAIL)


def _m_referral_reason(c, q):
    return _pct(c.session.scalars(select(c.m.Referral)), lambda r: (r.reason or "").strip())


def _m_referral_acceptance(c, q):
    refs = list(c.session.scalars(select(c.m.Referral).where(c.m.Referral.status == "Accepted")))
    return _pct(refs, lambda r: any(i.team_id == r.to_team_id and i.status == "Active" for i in r.patient.involvements))


def _m_ppd(c, q):
    return _pct([p for p in c.patients if p.end_of_life], lambda p: p.care_plan and p.care_plan.preferred_place_of_death)


def _m_respect(c, q):
    """Assessed from the registered representation, not by searching serialised text."""
    els = {e.id: e for e in C.DATA_ELEMENTS}
    reps = [b for b in els["NHC-DE-0086"].bindings if b.impl == "NCC-SPR"]
    structured = [b for b in reps if b.fidelity not in ("text", "lossy", "unassessed")]
    if not structured:
        return Measure(0, len(c.payloads), f"The registered representation in the published CarePlan is narrative "
                                           f"({', '.join(b.id for b in reps)}), so no receiver can act on it automatically.")
    return _pct(c.payloads, lambda pl: any(resolve(pl, b.path.partition(".")[2]) for b in structured))


def _m_respect_readable(c, q):
    return _pct(c.payloads, lambda pl: any("respect" in (n.get("text") or "").lower() for n in pl.get("note", [])))


def _m_meds(c, q):
    return _pct(_spr_items(c, "MedicationStatement"),
                lambda x: any(cd.get("system", "").startswith("https://dmd.nhs.uk")
                              for cd in x["medicationCodeableConcept"].get("coding", [])))


def _m_units(c, q):
    return _pct(_spr_items(c, "Observation"), lambda x: x["valueQuantity"].get("system") == "http://unitsofmeasure.org")


def _m_loinc(c, q):
    return _pct(_spr_items(c, "Observation"), lambda x: loinc_ok(x["code"]["coding"][0]["code"]),
                "Syntax (Mod 10) only. Membership of the release is assessed separately.")


def _m_loinc_member(c, q):
    obs = _spr_items(c, "Observation")
    codes = {x["code"]["coding"][0]["code"] for x in obs}
    known = {code: _known("http://loinc.org", code) for code in codes}
    return _tri(obs, lambda x: known[x["code"]["coding"][0]["code"]])


def _m_results_provenance(c, q):
    return _pct(_spr_items(c, "Observation"), lambda x: bool(x.get("meta", {}).get("source")))


def _inbox(c):
    return list(c.session.scalars(select(c.m.EventInbox).where(c.m.EventInbox.patient_id.is_not(None))))


def _m_events_delivered(c, q):
    if c.events is None:
        raise Unavailable("The event service log could not be retrieved. Delivery is unknown: reported as unavailable, "
                          "not as no events.")
    caseload = {p.nhs_number for p in c.patients}
    relevant = [e for e in c.events if (e.get("data") or {}).get("nhs_number") in caseload]
    return _pct(relevant, lambda e: bool(e.get("_delivered")), "Events in the event service log about people on the caseload.")


def _m_events_nhs(c, q):
    return _pct(c.session.scalars(select(c.m.EventInbox)), lambda e: nhs_ok(e.nhs_number), "All events received.")


def _m_events_assigned(c, q):
    return _pct(_inbox(c), lambda e: e.task_id is not None, "Assignment is task creation; it is not completion.")


def _m_events_ack(c, q):
    window = timedelta(days=1)

    def judge(e):
        t = e.task
        start = e.assigned_at or e.received_at
        if t and t.acknowledged_at:
            return t.acknowledged_at - start <= window
        return None if datetime.now() - start <= window else False
    rows = [e for e in _inbox(c) if e.task_id]
    return _tri(rows, judge, "Tasks not yet acknowledged but still within the day are unknown.", cause=D.UNKNOWN)


def _m_events_completed(c, q):
    rows = [e for e in _inbox(c) if e.task and e.task.status == "Done"]
    return _pct(rows, lambda e: bool((e.task.outcome or "").strip()), "Completed tasks raised by events.")


def _m_events_latency(c, q):
    return _pct([e for e in _inbox(c) if e.occurred_at],
                lambda e: (e.received_at - e.occurred_at) <= timedelta(days=1),
                "Notification latency: received minus occurred. Says nothing about response.")


MEASURES = {
    "efi_recorded": _m_efi, "local_sctid_valid": _m_sctid, "local_sct_member": _m_sct_member,
    "admissions_agree": _m_admissions, "reconciliations_current": _m_recon_current, "complex_derivable": _m_complex,
    "review_date_present": _m_review, "what_matters_present": _m_what_matters, "agreed_published": _m_published,
    "mdt_outcome_present": _m_mdt, "mdt_actions_assigned": _m_mdt_actions, "lead_professional_present": _m_lead,
    "consent_recorded": _m_consent, "nhs_valid": _m_nhs, "spr_national_code": _m_spr_national,
    "spr_duplicate_assessed_free": _m_spr_dup, "mapping_assured": _m_mapping_assured, "adoptions_conform": _m_adoptions,
    "policy_consistent": _m_policy, "referral_reason_present": _m_referral_reason,
    "referral_acceptance_recorded": _m_referral_acceptance, "preferred_place_present": _m_ppd,
    "respect_structured": _m_respect, "respect_readable": _m_respect_readable, "medicines_coded": _m_meds,
    "units_coded": _m_units, "loinc_valid": _m_loinc, "loinc_member": _m_loinc_member,
    "results_provenance": _m_results_provenance, "events_delivered": _m_events_delivered,
    "events_nhs_valid": _m_events_nhs, "events_assigned": _m_events_assigned, "events_acknowledged": _m_events_ack,
    "events_completed": _m_events_completed, "events_latency": _m_events_latency,
}


def derive_issues(results: list[BindingResult], schema: dict, reqs: list[RequirementResult],
                  decisions: Optional[list] = None) -> list[dict]:
    out = [{"id": i.id, "title": i.title, "kind": i.kind, "elements": i.elements, "description": i.description,
            "recommendation": i.recommendation, "origin": "Authored"} for i in C.ISSUES]
    n = 0

    def add(kind, title, elements, description, recommendation=""):
        nonlocal n
        n += 1
        out.append({"id": f"AUTO-{n:02d}", "title": title, "kind": kind, "elements": elements,
                    "description": description, "recommendation": recommendation, "origin": "Detected"})

    for r in results:
        if r.nonconforming:
            add("Value domain nonconformance", f"{r.impl} {r.path} holds values outside {r.checked_against}", [r.de],
                f"{r.nonconforming} value(s) do not conform. Examples: {', '.join(r.examples)}.",
                "Correct the implementation, or register the values if they are legitimate.")
        if r.exists is False:
            add("Orphan binding", f"Bound column {r.path} does not exist", [r.de],
                "The registry binds a data element to a column that is missing from the model or database.")
        if r.error:
            add("Assessment error", f"Check of {r.bid} failed to run", [r.de], r.error)
    for e in C.DATA_ELEMENTS:
        if e.status == "Superseded" and e.bindings:
            add("Superseded in use", f"{e.name} is superseded but still implemented", [e.id] + ([e.superseded_by] if e.superseded_by else []),
                f"Bound in {', '.join(sorted({b.impl for b in e.bindings}))}.")
        if not e.bindings:
            add("Registered, not implemented", f"{e.name} has no implementation", [e.id],
                "The element is registered but no system holds it yet.")
    for t, c in schema["undocumented"]:
        add("Undocumented data", f"Column {t}.{c} is not described by any data element", [],
            "Held in the neighbourhood database but not registered.", "Register a data element or remove the column.")
    for t, c in schema["model_not_in_db"]:
        add("Schema drift", f"Column {t}.{c} is in the application model but not the database", [],
            "The database has not been upgraded to the current model.")
    for q in reqs:
        if q.outcome == D.FAIL and q.criticality != "desirable":
            add("Not fit for purpose", f"{q.context} {q.requirement}: {q.text}", [],
                f"{q.criticality.capitalize()} requirement failed. {q.detail}")
    for d in decisions or []:
        if d["status"] in (D.UNSUPPORTED, D.NOT_ASSURED):
            add("Decision not supportable", f"{d['id']} {d['name']}: {d['status'].lower()}", [],
                f"{d['explanation']} Blocking: {', '.join(d['blocking'])}.")
    return out


def fidelity_label(f: str) -> str:
    return FIDELITY.get(f, f)
