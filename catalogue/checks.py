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
* fitness for purpose: each decision context's requirements are measured.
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

from . import content as C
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


def _known(system: str, code: str) -> bool:
    """Ask the terminology service whether the code exists in the code system."""
    from terminology import client as terminology
    return terminology.validate_code(system, str(code))["result"]


def conforms(vd, value) -> bool:
    if value is None or value == "":
        return True  # completeness is measured separately
    if vd.enumerated:
        v = str(value).lower() if isinstance(value, bool) else str(value)
        return v in {p[0] for p in vd.permissible}
    chk = vd.check
    if chk == "nhs":
        return nhs_ok(value)
    if chk == "sctid":
        return sctid_ok(value) and _known(vd.code_system, value)
    if chk == "loinc":
        return loinc_ok(value) and _known(vd.code_system, value)
    if chk == "icd10":
        return bool(_ICD10.match(str(value))) and _known(vd.code_system, value)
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
    exists: Optional[bool] = None
    population: int = 0
    populated: int = 0
    nonconforming: int = 0
    examples: list = field(default_factory=list)
    checked_against: str = ""
    note: str = ""

    @property
    def completeness(self) -> Optional[float]:
        return round(100 * self.populated / self.population, 1) if self.population else None

    @property
    def status(self) -> str:
        if self.exists is False:
            return "missing"
        if self.nonconforming:
            return "nonconforming"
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
    note: str = ""

    @property
    def pct(self) -> Optional[float]:
        return round(100 * self.numerator / self.denominator, 1) if self.denominator else None

    @property
    def met(self) -> Optional[bool]:
        if self.threshold is None or self.pct is None:
            return None
        return self.pct >= self.threshold


@dataclass
class Report:
    run_at: datetime
    source: str
    bindings: list[BindingResult]
    schema: dict
    requirements: list[RequirementResult]
    issues: list[dict]
    counts: dict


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


def _events_default() -> list[dict]:
    url = os.getenv("EVENTS_BASE_URL", "").rstrip("/")
    if not url:
        return []
    import httpx
    try:
        return httpx.get(f"{url}/events", params={"limit": 500}, timeout=5.0).json()
    except Exception:
        return []


EVENTS_SOURCE = _events_default  # replaced in tests


def _spr_records() -> dict:
    from spr.data import SRC, build_store
    from spr.main import annotate_condition
    store = build_store()
    for rec in store.values():
        gp = {c["code"]["coding"][0]["code"] for c in rec["Condition"] if c["meta"]["source"] == SRC + "gp-connect"}
        rec["Condition"] = [annotate_condition(c, gp) for c in rec["Condition"]]
    return store


# --------------------------------------------------------------------------- run

def run() -> Report:
    from app import models as m
    from app.db import Base
    from app.fhir import patient_bundle
    from app.services import care_plan_state, is_complex
    from app.spr_client import care_plan_resource

    vds = {v.id: v for v in C.VALUE_DOMAINS}
    session, source, engine = _ncc_session()
    try:
        patients = list(session.scalars(select(m.Patient)))
        spr = _spr_records()

        # Resources per FHIR implementation
        fhir_res: dict[str, list[dict]] = {"NCC-FHIR": [], "NCC-SPR": [], "SPR": []}
        for p in patients:
            fhir_res["NCC-FHIR"] += [e["resource"] for e in patient_bundle(p, "http://ncc.local")["entry"]]
            if p.care_plan:
                fhir_res["NCC-SPR"].append(care_plan_resource(p))
        for rec in spr.values():
            for items in rec.values():
                fhir_res["SPR"] += items
        events = EVENTS_SOURCE()

        # Schema coverage
        model_cols = {(t.name, c.name) for t in Base.metadata.sorted_tables for c in t.columns}
        db_cols = set()
        insp = inspect(engine)
        for t in insp.get_table_names():
            for c in insp.get_columns(t):
                db_cols.add((t, c["name"]))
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
            "model_not_in_db": sorted(model_cols - db_cols), "db_not_in_model": sorted(db_cols - model_cols),
        }
        documentable = schema["columns"] - schema["structural"]
        schema["coverage"] = round(100 * schema["bound"] / documentable, 1) if documentable else 100.0

        # Binding checks
        results: list[BindingResult] = []
        tables = {t.name: t for t in Base.metadata.sorted_tables}
        for e in C.DATA_ELEMENTS:
            for b in e.bindings:
                vd_id = e.vd if b.vd is None else b.vd
                vd = vds.get(vd_id) if vd_id else None
                check_vd = vd if (vd and b.fidelity not in ("text",)) else None
                r = BindingResult(e.id, b.impl, b.path, b.fidelity, checked_against=check_vd.id if check_vd else "")
                if b.impl == "NCC-DB":
                    t, _, c = b.path.partition(".")
                    r.exists = (t, c) in model_cols and (t, c) in db_cols
                    if r.exists:
                        values = [row[0] for row in session.execute(select(tables[t].c[c]))]
                        r.population = len(values)
                        r.populated = sum(1 for v in values if v not in (None, ""))
                        bad = [v for v in values if check_vd and not conforms(check_vd, v)]
                        r.nonconforming, r.examples = len(bad), sorted({str(v) for v in bad})[:6]
                elif b.impl in fhir_res:
                    rtype, _, sub = b.path.partition(".")
                    pool = fhir_res[b.impl] if rtype == "*" else [x for x in fhir_res[b.impl] if x.get("resourceType") == rtype]
                    r.exists = True
                    r.population = len(pool)
                    vals_all = []
                    for res in pool:
                        vals = resolve(res, sub)
                        if vals:
                            r.populated += 1
                        vals_all += [v for v in vals if not isinstance(v, (dict, list))]
                    bad = [v for v in vals_all if check_vd and not conforms(check_vd, v)]
                    r.nonconforming, r.examples = len(bad), sorted({str(v) for v in bad})[:6]
                    if r.population and not r.populated:
                        r.note = "Path never populated."
                elif b.impl == "TERM":
                    from terminology import client as terminology
                    kind, _, rid = b.path.partition("/")
                    res = terminology.read(kind, rid)
                    r.exists = res is not None
                    if res:
                        size = (res.get("count") if kind == "CodeSystem" else
                                terminology.expand_total(res["url"]) if kind == "ValueSet" else
                                sum(len(g["element"]) for g in res.get("group", [])))
                        r.population = r.populated = size or 0
                        r.note = f"{res.get('title', rid)}: {size} {'codes' if kind != 'ConceptMap' else 'source codes mapped'}."
                elif b.impl == "EVENTS":
                    r.exists = True
                    r.population = len(events)
                    vals_all = []
                    for evt in events:
                        vals = resolve(evt, b.path)
                        if vals:
                            r.populated += 1
                        vals_all += [v for v in vals if not isinstance(v, (dict, list))]
                    bad = [v for v in vals_all if check_vd and not conforms(check_vd, v)]
                    r.nonconforming, r.examples = len(bad), sorted({str(v) for v in bad})[:6]
                    if not events:
                        r.note = "No events published yet, or the event service is not configured."
                else:
                    r.note = "Not machine-checked (derivation or request header)."
                results.append(r)

        # Decision context measures
        ctx = _Ctx(session=session, patients=patients, spr=spr, payloads=fhir_res["NCC-SPR"],
                   is_complex=is_complex, care_plan_state=care_plan_state, m=m)
        reqs = []
        for dc in C.DECISION_CONTEXTS:
            for q in dc.requirements:
                rr = RequirementResult(dc.id, q.id, q.text, q.threshold)
                if q.measure:
                    rr.numerator, rr.denominator, rr.note = MEASURES[q.measure](ctx)
                else:
                    rr.note = _QUALITATIVE.get((dc.id, q.id), "")
                reqs.append(rr)

        issues = derive_issues(results, schema, reqs)
        counts = {
            "elements": len(C.DATA_ELEMENTS), "concepts": len(C.DATA_ELEMENT_CONCEPTS),
            "value_domains": len(C.VALUE_DOMAINS), "value_maps": len(C.VALUE_MAPS),
            "contexts": len(C.DECISION_CONTEXTS), "bindings": len(results),
            "patients": len(patients), "spr_records": len(spr),
            "fhir_resources": {k: len(v) for k, v in fhir_res.items()}, "events": len(events),
        }
        return Report(datetime.now().replace(microsecond=0), source, results, schema, reqs, issues, counts)
    finally:
        session.close()
        engine.dispose()


@dataclass
class _Ctx:
    session: Session
    patients: list
    spr: dict
    payloads: list
    is_complex: Any
    care_plan_state: Any
    m: Any


def _pct(items, pred):
    items = list(items)
    return sum(1 for i in items if pred(i)), len(items)


def _agreed(c):
    return [p.care_plan for p in c.patients if p.care_plan and p.care_plan.status == "Agreed"]


def _spr_items(c, rtype):
    return [x for rec in c.spr.values() for x in rec.get(rtype, [])]


def _m_efi(c):
    return (*_pct(c.patients, lambda p: p.efi_category), "")


def _m_sctid(c):
    return (*_pct([x for p in c.patients for x in p.conditions], lambda x: sctid_ok(x.snomed_code)), "")


def _m_admissions(c):
    cutoff = (date.today() - timedelta(days=365)).isoformat()
    people = [p for p in c.patients if p.nhs_number in c.spr]
    n, d = _pct(people, lambda p: p.nel_admissions_12m == sum(
        1 for e in c.spr[p.nhs_number]["Encounter"] if e["period"]["start"] >= cutoff))
    return n, d, "Compares the locally recorded count with SPR admissions in the last 365 days."


def _m_review(c):
    return (*_pct(_agreed(c), lambda cp: cp.review_date), "")


def _m_what_matters(c):
    return (*_pct(_agreed(c), lambda cp: (cp.what_matters or "").strip()), "")


def _m_published(c):
    return (*_pct(_agreed(c), lambda cp: cp.spr_version), "Counts agreed plans with an SPR version recorded.")


def _m_mdt(c):
    cases = list(c.session.scalars(select(c.m.MDTCase).where(c.m.MDTCase.status == "Discussed")))
    return (*_pct(cases, lambda x: (x.outcome or "").strip()), "")


def _m_lead(c):
    return (*_pct([p for p in c.patients if c.is_complex(p)], lambda p: p.lead_practitioner_id), "")


def _m_consent(c):
    return (*_pct(c.patients, lambda p: p.consent_to_share is not None), "")


def _m_nhs(c):
    return (*_pct(c.patients, lambda p: nhs_ok(p.nhs_number)), "")


def _m_spr_national(c):
    def national(cond):
        systems = [x["system"] for x in cond["code"]["coding"]]
        return "http://snomed.info/sct" in systems
    return (*_pct(_spr_items(c, "Condition"), national),
            "SNOMED CT primary codes, plus ICD-10 codes the SPR could translate. Local codes fail.")


def _m_spr_dupfree(c):
    return (*_pct(_spr_items(c, "Condition"),
                  lambda x: not any(t["code"] == "possible-duplicate" for t in x["meta"].get("tag", []))), "")


def _m_referral_reason(c):
    return (*_pct(c.session.scalars(select(c.m.Referral)), lambda r: (r.reason or "").strip()), "")


def _m_ppd(c):
    return (*_pct([p for p in c.patients if p.end_of_life],
                  lambda p: p.care_plan and p.care_plan.preferred_place_of_death), "")


def _m_respect(c):
    def structured(payload):
        stripped = {k: v for k, v in payload.items() if k not in ("note", "contained", "description")}
        return "respect" in json.dumps(stripped).lower()
    return (*_pct(c.payloads, structured), "ReSPECT is published only inside CarePlan.note text.")


def _m_meds(c):
    return (*_pct(_spr_items(c, "MedicationStatement"),
                  lambda x: any(cd.get("system", "").startswith("https://dmd.nhs.uk")
                                for cd in x["medicationCodeableConcept"].get("coding", []))), "")


def _m_units(c):
    return (*_pct(_spr_items(c, "Observation"),
                  lambda x: x["valueQuantity"].get("system") == "http://unitsofmeasure.org"), "")


def _m_loinc(c):
    return (*_pct(_spr_items(c, "Observation"), lambda x: loinc_ok(x["code"]["coding"][0]["code"])), "")


def _inbox(c):
    return list(c.session.scalars(select(c.m.EventInbox).where(c.m.EventInbox.patient_id.is_not(None))))


def _m_events_actioned(c):
    return (*_pct(_inbox(c), lambda e: e.status == "Actioned"), "Events about people with a neighbourhood record.")


def _m_events_nhs(c):
    return (*_pct(c.session.scalars(select(c.m.EventInbox)), lambda e: nhs_ok(e.nhs_number)), "All events received.")


def _m_events_timely(c):
    return (*_pct([e for e in _inbox(c) if e.occurred_at],
                  lambda e: (e.received_at - e.occurred_at) <= timedelta(days=1)), "Received minus occurred.")


MEASURES = {
    "efi_recorded": _m_efi, "local_sctid_valid": _m_sctid, "admissions_agree": _m_admissions,
    "review_date_present": _m_review, "what_matters_present": _m_what_matters, "agreed_published": _m_published,
    "mdt_outcome_present": _m_mdt, "lead_professional_present": _m_lead, "consent_recorded": _m_consent,
    "nhs_valid": _m_nhs, "spr_national_code": _m_spr_national, "spr_duplicate_free": _m_spr_dupfree,
    "referral_reason_present": _m_referral_reason, "preferred_place_present": _m_ppd, "respect_structured": _m_respect,
    "medicines_coded": _m_meds, "units_coded": _m_units, "loinc_valid": _m_loinc,
    "events_actioned": _m_events_actioned, "events_nhs_valid": _m_events_nhs, "events_timely": _m_events_timely,
}
_QUALITATIVE = {
    ("NHC-DC-01", "R4"): "Not met: the risk score uses NHC-DE-0015 (superseded) rather than NHC-DE-0016.",
    ("NHC-DC-04", "R3"): "Enforced by the SPR, which refuses requests without a relationship and logs the asserted basis.",
    ("NHC-DC-06", "R2"): "Not met: NHC-VM-04 maps 'Soon' approximately and NHC-VM-05 collapses two states.",
}


def derive_issues(results: list[BindingResult], schema: dict, reqs: list[RequirementResult]) -> list[dict]:
    els = {e.id: e for e in C.DATA_ELEMENTS}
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
        if q.met is False:
            add("Not fit for purpose", f"{q.context} {q.requirement}: {q.text}", [],
                f"Measured {q.pct}% against a requirement of {q.threshold:g}%.")
    return out


def fidelity_label(f: str) -> str:
    return FIDELITY.get(f, f)
