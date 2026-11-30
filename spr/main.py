"""Simulated Single Patient Record (SPR).

A stand-in for the national SPR, shaped by what has been published about it:
it connects to existing sources rather than replacing them (federated query to
the GP record and a regional shared care record), holds some data centrally
(pathology and vaccinations), applies tiered role-based access, offers a FHIR
API, and gives patients a view of their record with the ability to contribute.

This is NOT an NHS England service and does not reflect its actual design.
"""
from __future__ import annotations

import copy
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from terminology import client as terminology
from terminology.content import BASE as TERM_BASE

from . import publisher, store
from .data import CONCEPT_MAP, DQ, ICD10, LOCAL_DX, NHS_SYSTEM, SNOMED, SOURCES, SRC, build_store

ICD10_MAP = f"{TERM_BASE}/ConceptMap/icd10-to-snomed"
LOCAL_MAP = f"{TERM_BASE}/ConceptMap/riverside-general-to-snomed"
# FHIR R4 equivalence is read from target to source; turn it into plain words.
_EQUIV_WORDS = {"equivalent": "equivalent", "wider": "source is narrower than target",
                "narrower": "source is broader than target"}

STORE: dict[str, dict] = {}
CAREPLANS: dict[str, dict] = {}
AUDIT: list[dict] = []

# Tiered, role-based access. A live service would derive the tier from CIS2 RBAC codes.
TIERS = {
    "clinical": ["Patient", "Condition", "MedicationStatement", "AllergyIntolerance", "Observation",
                 "Immunization", "Encounter", "CarePlan"],
    "care": ["Patient", "Condition", "AllergyIntolerance", "Encounter", "CarePlan"],
    "support": ["Patient", "AllergyIntolerance", "CarePlan"],
}
WRITE_TIERS = {"clinical", "care"}
ORDER = TIERS["clinical"]


@asynccontextmanager
async def lifespan(_: FastAPI):
    load()
    yield


def load() -> None:
    """Regenerate the synthetic base content, then replay what was received and persisted."""
    if not STORE:
        STORE.update(build_store())
    CAREPLANS.update(store.load_careplans())
    for nhs, res in store.load_resources():
        items = STORE.get(nhs, {}).setdefault(res["resourceType"], [])
        items[:] = [r for r in items if r["id"] != res["id"]] + [res]


app = FastAPI(title="Simulated Single Patient Record", version="0.1.0", lifespan=lifespan,
              description="A simulated SPR for demonstrating neighbourhood interoperability. Synthetic data. "
                          "Not an NHS England service.")
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
templates.env.globals["SOURCES"] = SOURCES
templates.env.globals["CATALOGUE_URL"] = __import__("os").getenv("CATALOGUE_PUBLIC_URL", "")


def _now() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def fhir(body: dict, status: int = 200) -> JSONResponse:
    return JSONResponse(body, status_code=status, media_type="application/fhir+json")


def outcome(severity: str, code: str, text: str, status: int) -> JSONResponse:
    return fhir({"resourceType": "OperationOutcome",
                 "issue": [{"severity": severity, "code": code, "diagnostics": text}]}, status)


@dataclass
class Context:
    user: str
    org: str
    tier: str
    relationship: str
    break_glass: Optional[str]


def context(request: Request) -> Context | JSONResponse:
    h = request.headers
    tier = h.get("x-spr-role-tier", "")
    rel = h.get("x-spr-legitimate-relationship", "")
    if tier not in TIERS:
        return outcome("error", "security", "Missing or unknown access tier (X-SPR-Role-Tier)", 401)
    if not rel:
        _audit(h.get("x-spr-user", "unknown"), h.get("x-spr-org", ""), "Access refused", None,
               "No legitimate relationship asserted", tier)
        return outcome("error", "forbidden", "A legitimate relationship must be asserted for direct care access", 403)
    return Context(h.get("x-spr-user", "unknown"), h.get("x-spr-org", ""), tier, rel, h.get("x-spr-break-glass") or None)


def _audit(user, org, action, nhs, detail, tier="", break_glass=False):
    AUDIT.insert(0, {"at": _now(), "user": user, "org": org, "action": action, "nhs": nhs,
                     "detail": detail, "tier": tier, "break_glass": break_glass})
    del AUDIT[500:]


def _nhs(identifier: str) -> str:
    return identifier.split("|")[-1].replace(" ", "")


# --------------------------------------------------------------------------- semantic annotation

# Extensions in the demonstrator's own namespace. They are not national or UK Core extensions.
EXT_MAPPING = "https://spr.example/StructureDefinition/semantic-mapping"
EXT_ASSESSMENT = "https://spr.example/StructureDefinition/semantic-assessment"
SEMANTIC_FLAGS = {
    "terminology-unavailable": "A required terminology operation could not be performed.",
    "translation-not-assessed": "No determination of mapping availability has been made.",
    "duplicate-status-unknown": "Duplicate assessment could not be completed.",
    "validation-not-assessed": "Code validity could not be established.",
    "cached-translation": "Translation relies on previously obtained evidence.",
    "terminology-version-mismatch": "Available evidence relates to an incompatible terminology version.",
    "semantic-review-required": "Automated interpretation is insufficient for the proposed use.",
}


def _flag(tags: list, code: str, display: str = "") -> None:
    if not any(t["code"] == code for t in tags):
        tags.append({"system": DQ, "code": code, "display": display or SEMANTIC_FLAGS.get(code, code)})


def _duplicate_assessment(code: str, gp_codes: set[str]) -> tuple[str, list]:
    """Ask the terminology service whether the concept is the same as, or more specific than, a GP-recorded concept.
    Returns (possible-duplicate | none-found | unknown, the operations that could not complete).
    A failed or unanswerable subsumption check never counts as 'not a duplicate'."""
    failed = []
    for g in sorted(gp_codes):
        r = terminology.subsumes(code, g)
        if r.ok and r.value in ("equivalent", "subsumed-by"):
            return "possible-duplicate", []
        if not r.ok or r.value is None:
            failed.append(r)
    return ("unknown", failed) if failed else ("none-found", [])


def _ext(url: str, parts: dict) -> dict:
    out = []
    for k, v in parts.items():
        if v is None or v == "":
            continue
        key = {"source": "valueCoding", "target": "valueCoding", "equivalence": "valueCode", "evidence": "valueCode",
               "conceptMap": "valueCanonical", "assessedAt": "valueDateTime", "outcome": "valueCode",
               "operationStatus": "valueCode"}.get(k, "valueString")
        out.append({"url": k, key: v})
    return {"url": url, "extension": out}


def annotate_condition(res: dict, gp_codes: set[str]) -> dict:
    """Apply concept mapping and data-quality flags at query time, using the shared terminology service.

    The original coding stays authoritative and is never altered. A mapping is recorded separately, with its
    provenance (concept map, version, equivalence, when and from what evidence), in an extension. When the
    terminology service cannot be used, the original resource, code, code system, source and display are kept
    and the condition is annotated with what could not be established."""
    res = copy.deepcopy(res)
    coding = res["code"]["coding"][0]
    tags: list = []
    exts: list = []
    duplicate, dup_failed = "not-required", []
    hospital = res["meta"]["source"] != SRC + "gp-connect"
    if coding["system"] in (ICD10, LOCAL_DX):
        is_icd = coding["system"] == ICD10
        label = f"ICD-10 {coding['code']}" if is_icd else f"local code {coding['code']}"
        t = terminology.translate(coding["system"], coding["code"], SNOMED, ICD10_MAP if is_icd else LOCAL_MAP)
        if t.status == terminology.VERSION_MISMATCH:
            _flag(tags, "terminology-version-mismatch", t.message)
        if not t.ok:
            if t.status != terminology.VERSION_MISMATCH:
                _flag(tags, "terminology-unavailable", f"Translation of {label} could not be performed ({t.status}).")
            _flag(tags, "translation-not-assessed",
                  f"Whether {label} has a national equivalent has not been determined. The original code and display are shown.")
            duplicate = "unknown"
            _flag(tags, "duplicate-status-unknown")
            _flag(tags, "semantic-review-required")
        else:
            match = next((m for m in t.value["match"] if m["equivalence"] not in ("unmatched", None) and m["concept"]), None)
            if t.cached:
                _flag(tags, "cached-translation", f"Translation of {label} relies on evidence {t.cache_age_seconds}s old "
                                                  f"(release {t.release}).")
            if match:
                target = match["concept"]
                rel = _EQUIV_WORDS.get(match["equivalence"], match["equivalence"])
                exts.append(_ext(EXT_MAPPING, {
                    "source": {"system": coding["system"], "code": coding["code"], "display": coding.get("display")},
                    "target": {"system": SNOMED, "code": target["code"], "display": target.get("display")},
                    "equivalence": match["equivalence"], "conceptMap": f"{t.concept_map}|{t.concept_map_version or ''}",
                    "release": t.release, "evidence": t.source, "assessedAt": t.evaluated_at.isoformat(),
                    "comment": match.get("comment") or None}))
                duplicate, dup_failed = _duplicate_assessment(target["code"], gp_codes)
                if duplicate == "possible-duplicate":
                    _flag(tags, "possible-duplicate",
                          f"Possible duplicate of a GP-recorded condition. {label} maps to SNOMED CT {target['code']} ({rel}).")
                else:
                    _flag(tags, "mapped-from-icd10" if is_icd else "mapped-from-local-code",
                          f"Mapped from {label} to SNOMED CT {target['code']} ({rel}) by the terminology service.")
                if match["equivalence"] != "equivalent":
                    _flag(tags, "semantic-review-required",
                          f"The mapping is {match['equivalence']}, not equivalent: the national concept is not the "
                          "same as the recorded one.")
            elif is_icd:
                duplicate = "not-assessable"
                _flag(tags, "unmapped-code", f"ICD-10 {coding['code']} has no SNOMED CT mapping in the terminology service.")
            else:
                duplicate = "not-assessable"
                _flag(tags, "unmapped-local-code", "Local hospital code with no national equivalent in the terminology "
                                                   "service. Its meaning cannot be verified outside the hospital.")
    elif coding["system"] == SNOMED and hospital:
        v = terminology.validate_code(SNOMED, coding["code"])
        if not v.ok:
            _flag(tags, "validation-not-assessed")
            _flag(tags, "terminology-unavailable", f"Code validation could not be performed ({v.status}).")
        duplicate, dup_failed = _duplicate_assessment(coding["code"], gp_codes)
        if duplicate == "none-found":
            _flag(tags, "not-in-gp-record", "Recorded in hospital. Not yet present in the GP record.")
    if duplicate == "unknown":
        _flag(tags, "duplicate-status-unknown")
        if dup_failed:
            _flag(tags, "terminology-unavailable", f"Duplicate assessment could not be completed ({dup_failed[0].status}).")
    if hospital or exts:
        exts.append(_ext(EXT_ASSESSMENT, {"outcome": duplicate, "operationStatus": terminology.SUCCESS
                                          if duplicate != "unknown" else (dup_failed[0].status if dup_failed else "UNAVAILABLE"),
                                          "assessedAt": _now(), "assessment": "duplicate"}))
    if tags:
        res["meta"]["tag"] = tags
    if exts:
        res["extension"] = res.get("extension", []) + exts
    return res


def mapping_of(res: dict) -> Optional[dict]:
    """Read the semantic-mapping extension back into a flat dict."""
    for e in res.get("extension", []):
        if e["url"] == EXT_MAPPING:
            return {x["url"]: next(v for k, v in x.items() if k.startswith("value")) for x in e["extension"]}
    return None


def duplicate_of(res: dict) -> Optional[str]:
    for e in res.get("extension", []):
        if e["url"] == EXT_ASSESSMENT:
            return next((x["valueCode"] for x in e["extension"] if x["url"] == "outcome"), None)
    return None


# --------------------------------------------------------------------------- FHIR API

@app.get("/healthz", include_in_schema=False)
def healthz():
    return {"status": "ok", "patients": len(STORE)}


@app.get("/fhir/metadata", tags=["FHIR"])
def capability():
    return fhir({
        "resourceType": "CapabilityStatement", "status": "active", "kind": "instance", "date": _now(),
        "fhirVersion": "4.0.1", "format": ["application/fhir+json"],
        "software": {"name": "Simulated Single Patient Record", "version": "0.1.0"},
        "rest": [{"mode": "server", "operation": [{"name": "summary", "definition": "Patient/$summary"}],
                  "resource": [{"type": t, "interaction": [{"code": "read"}, {"code": "search-type"}]} for t in ORDER]
                  + [{"type": "CarePlan", "interaction": [{"code": "update"}]}]}],
    })


@app.get("/fhir/Patient/$summary", tags=["FHIR"])
def patient_summary(identifier: str, request: Request):
    """Patient summary assembled across federated sources and central stores,
    filtered by the caller's access tier."""
    ctx = context(request)
    if isinstance(ctx, JSONResponse):
        return ctx
    nhs = _nhs(identifier)
    rec = STORE.get(nhs)
    if not rec:
        _audit(ctx.user, ctx.org, "Summary requested: no record", nhs, "", ctx.tier)
        return outcome("error", "not-found", f"No SPR record for NHS number {nhs}", 404)
    gp_codes = {c["code"]["coding"][0]["code"] for c in rec["Condition"] if c["meta"]["source"] == SRC + "gp-connect"}
    allowed = TIERS[ctx.tier]
    entries, withheld = [], []
    for rtype in ORDER:
        items = rec.get(rtype, []) if rtype != "CarePlan" else ([CAREPLANS[nhs]] if nhs in CAREPLANS else [])
        if rtype not in allowed:
            if items:
                withheld.append(rtype)
            continue
        for r in items:
            r = annotate_condition(r, gp_codes) if rtype == "Condition" else r
            entries.append({"fullUrl": f"urn:spr:{r['resourceType']}/{r['id']}", "resource": r})
    issues = [{"severity": "information", "code": "suppressed",
               "diagnostics": f"Withheld for access tier '{ctx.tier}': {', '.join(withheld)}"}] if withheld else []
    entries.append({"resource": {"resourceType": "OperationOutcome",
                                 "issue": issues or [{"severity": "information", "code": "informational",
                                                      "diagnostics": "Complete for access tier"}]}})
    _audit(ctx.user, ctx.org, "Patient summary retrieved", nhs,
           f"{len(entries) - 1} resources; basis: {ctx.relationship}" + (f"; withheld: {', '.join(withheld)}" if withheld else ""),
           ctx.tier, bool(ctx.break_glass))
    return fhir({"resourceType": "Bundle", "type": "collection", "timestamp": _now(), "entry": entries})


@app.get("/fhir/CarePlan", tags=["FHIR"])
def careplan_search(patient: str, request: Request):
    ctx = context(request)
    if isinstance(ctx, JSONResponse):
        return ctx
    nhs = _nhs(patient)
    items = [CAREPLANS[nhs]] if nhs in CAREPLANS and "CarePlan" in TIERS[ctx.tier] else []
    return fhir({"resourceType": "Bundle", "type": "searchset", "total": len(items),
                 "entry": [{"resource": r} for r in items]})


@app.put("/fhir/CarePlan/{rid}", tags=["FHIR"])
async def careplan_update(rid: str, request: Request):
    """Contribute (create or replace) the personalised care and support plan.
    Notes contributed by the patient are preserved across professional updates."""
    ctx = context(request)
    if isinstance(ctx, JSONResponse):
        return ctx
    if ctx.tier not in WRITE_TIERS:
        _audit(ctx.user, ctx.org, "Care plan write refused", None, "Tier not permitted to write", ctx.tier)
        return outcome("error", "forbidden", f"Access tier '{ctx.tier}' may not contribute care plans", 403)
    body = await request.json()
    if body.get("resourceType") != "CarePlan":
        return outcome("error", "invalid", "Body must be a CarePlan", 400)
    nhs = _nhs(body.get("subject", {}).get("identifier", {}).get("value", ""))
    if nhs not in STORE:
        return outcome("error", "not-found", "Subject NHS number not known to the SPR", 422)
    existing = CAREPLANS.get(nhs)
    patient_notes = [nt for nt in (existing or {}).get("note", []) if nt.get("authorReference", {}).get("type") == "Patient"]
    version = int((existing or {}).get("meta", {}).get("versionId", "0")) + 1
    body["id"] = rid
    body["meta"] = {"versionId": str(version), "lastUpdated": _now(), "source": SRC + "int-riverside"}
    body["note"] = [nt for nt in body.get("note", []) if nt.get("authorReference", {}).get("type") != "Patient"] + patient_notes
    CAREPLANS[nhs] = body
    store.save_careplan(nhs, body)
    _audit(ctx.user, ctx.org, "Care plan contributed", nhs, f"Version {version}; status {body.get('status')}", ctx.tier)
    return fhir(body, 201 if version == 1 else 200)


# --------------------------------------------------------------------------- console and patient view

def _view(nhs: str) -> dict:
    rec = STORE[nhs]
    gp = {c["code"]["coding"][0]["code"] for c in rec["Condition"] if c["meta"]["source"] == SRC + "gp-connect"}
    return {"rec": rec, "conditions": [annotate_condition(c, gp) for c in rec["Condition"]], "cp": CAREPLANS.get(nhs)}


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def console(request: Request):
    counts = {}
    for rec in STORE.values():
        for rtype, items in rec.items():
            for r in items:
                key = SOURCES.get(r["meta"]["source"], r["meta"]["source"])
                counts.setdefault(key, {}).setdefault(rtype, 0)
                counts[key][rtype] += 1
    flags = {}
    for nhs in STORE:
        for c in _view(nhs)["conditions"]:
            for t in c["meta"].get("tag", []):
                flags[t["code"]] = flags.get(t["code"], 0) + 1
    people = sorted(((nhs, rec["Patient"][0]) for nhs, rec in STORE.items()),
                    key=lambda x: x[1]["name"][0]["family"])
    live = sorted(((nhs, e) for nhs, rec in STORE.items() for e in rec.get("Encounter", []) if "-live-" in e["id"]),
                  key=lambda x: x[1]["meta"]["lastUpdated"], reverse=True)
    return templates.TemplateResponse(request, "console.html", {
        "patients": len(STORE), "counts": counts, "careplans": CAREPLANS, "audit": AUDIT[:120],
        "flags": flags, "concept_map": CONCEPT_MAP, "tiers": TIERS, "people": people, "live": live,
        "in_progress": {nhs for nhs, e in live if e["status"] == "in-progress"},
        "events_on": publisher.enabled(), "persistent": store.persistent(), "msg": request.query_params.get("msg"),
        "terminology_remote": terminology.remote(), "term_state": terminology.probe(), "semantic_flags": SEMANTIC_FLAGS,
        "term_cache": terminology.cache_stats()})


@app.get("/patient-view", response_class=HTMLResponse, include_in_schema=False)
def patient_view_start(request: Request, nhs: str = ""):
    if nhs:
        return RedirectResponse(f"/patient-view/{_nhs(nhs)}", status_code=303)
    sample = sorted(STORE)[:6]
    return templates.TemplateResponse(request, "patient_start.html", {"sample": sample, "store": STORE})


@app.get("/patient-view/{nhs}", response_class=HTMLResponse, include_in_schema=False)
def patient_view(nhs: str, request: Request):
    if nhs not in STORE:
        return RedirectResponse("/patient-view", status_code=303)
    _audit("Patient (simulated login)", "Patient view", "Patient viewed own record", nhs, "")
    return templates.TemplateResponse(request, "patient_view.html", {"nhs": nhs, **_view(nhs),
                                                                     "saved": request.query_params.get("saved")})


@app.post("/patient-view/{nhs}/what-matters", include_in_schema=False)
def patient_contribute(nhs: str, text: str = Form(...)):
    if nhs not in STORE or not text.strip():
        return RedirectResponse(f"/patient-view/{nhs}", status_code=303)
    p = STORE[nhs]["Patient"][0]
    cp = CAREPLANS.get(nhs) or {
        "resourceType": "CarePlan", "id": f"pcsp-{nhs}", "status": "draft", "intent": "plan",
        "title": "Personalised care and support plan",
        "subject": {"identifier": {"system": NHS_SYSTEM, "value": nhs}}, "note": [],
        "meta": {"versionId": "0", "source": SRC + "patient"}}
    cp.setdefault("note", []).append({
        "authorReference": {"type": "Patient", "reference": f"Patient/{p['id']}", "display": "Patient"},
        "time": _now(), "text": text.strip()})
    cp["meta"]["lastUpdated"] = _now()
    CAREPLANS[nhs] = cp
    store.save_careplan(nhs, cp)
    _audit("Patient (simulated login)", "Patient view", "Patient contributed 'what matters to me'", nhs, text.strip()[:80])
    ok, detail = publisher.publish("care-plan-patient-contribution", nhs, p["generalPractitioner"][0]["display"],
                                   SRC + "patient", f"CarePlan/{cp['id']}", "")
    _audit("SPR", "Event publication", "Event published" if ok else "Event not published", nhs, detail)
    return RedirectResponse(f"/patient-view/{nhs}?saved=1", status_code=303)


# --------------------------------------------------------------------------- simulated hospital events

def _find(rtype: str, rid: str) -> tuple[Optional[str], Optional[dict]]:
    for nhs, rec in STORE.items():
        for r in rec.get(rtype, []):
            if r["id"] == rid:
                return nhs, r
    return None, None


@app.get("/fhir/Condition/{rid}", tags=["FHIR"])
def condition_read(rid: str, request: Request):
    """Read one Condition, annotated as in the summary. Used by the neighbourhood application to validate a
    reconciliation request server-side instead of trusting the code and display a browser submitted."""
    ctx = context(request)
    if isinstance(ctx, JSONResponse):
        return ctx
    if "Condition" not in TIERS[ctx.tier]:
        return outcome("error", "forbidden", "Conditions are not available at this access tier", 403)
    nhs, res = _find("Condition", rid)
    if not res:
        return outcome("error", "not-found", f"Condition/{rid} not found", 404)
    gp = {c["code"]["coding"][0]["code"] for c in STORE[nhs]["Condition"] if c["meta"]["source"] == SRC + "gp-connect"}
    _audit(ctx.user, ctx.org, "Read Condition", nhs, f"Condition/{rid}; basis: {ctx.relationship}", ctx.tier,
           bool(ctx.break_glass))
    return fhir(annotate_condition(res, gp))


@app.get("/demo/terminology-cache", tags=["Demonstration"])
def demo_cache():
    return {"cache": terminology.cache_stats(), "terminology": terminology.probe()}


@app.post("/demo/terminology-cache", tags=["Demonstration"])
async def demo_cache_set(request: Request):
    """Demonstration only: clear the SPR's cached terminology evidence ({"action": "clear"}) or set the permitted
    age ({"action": "max-age", "operation": "translate", "seconds": 30}; operation "all" or "reset")."""
    data = dict(await request.form()) if "form" in request.headers.get("content-type", "") else await request.json()
    action = data.get("action", "clear")
    if action == "clear":
        terminology.clear_cache()
    elif action == "max-age":
        terminology.set_max_age(data.get("operation", "all"), int(data.get("seconds", 0)))
    elif action == "reset":
        terminology.reset_policy()
    if "form" in request.headers.get("content-type", ""):
        return RedirectResponse(f"/?msg=Terminology cache: {action}", 303)
    return terminology.cache_stats()


@app.get("/fhir/Encounter/{rid}", tags=["FHIR"])
def encounter_read(rid: str, request: Request):
    """Read one encounter (the target of an event's dataref). Clinical and care tiers only."""
    ctx = context(request)
    if isinstance(ctx, JSONResponse):
        return ctx
    if "Encounter" not in TIERS[ctx.tier]:
        return outcome("error", "forbidden", f"Access tier '{ctx.tier}' may not read encounters", 403)
    nhs, enc = _find("Encounter", rid)
    if not enc:
        return outcome("error", "not-found", f"Encounter/{rid} not found", 404)
    _audit(ctx.user, ctx.org, "Encounter read", nhs, rid, ctx.tier)
    return fhir(enc)


@app.post("/console/hospital-event", include_in_schema=False)
def hospital_event(nhs: str = Form(...), event: str = Form(...), reason: str = Form("")):
    """Simulate Riverside General recording an admission or discharge in the shared care record."""
    if nhs not in STORE:
        return RedirectResponse("/?msg=Unknown+NHS+number", status_code=303)
    rec = STORE[nhs]
    patient = rec["Patient"][0]
    today = datetime.now().date().isoformat()
    if event == "admission":
        enc = {"resourceType": "Encounter", "id": f"enc-{nhs}-live-{datetime.now():%Y%m%d%H%M%S}",
               "meta": {"source": SRC + "shcr-riverside", "lastUpdated": _now()}, "status": "in-progress",
               "class": {"system": "http://terminology.hl7.org/CodeSystem/v3-ActCode", "code": "IMP", "display": "inpatient encounter"},
               "type": [{"text": "Emergency admission"}],
               "subject": {"reference": f"Patient/{patient['id']}", "identifier": {"system": NHS_SYSTEM, "value": nhs}},
               "period": {"start": today}, "reasonCode": [{"text": reason.strip() or "Emergency admission"}],
               "serviceProvider": {"display": "Riverside General Hospital"}}
        rec.setdefault("Encounter", []).append(enc)
        etype = "hospital-admission"
    elif event == "discharge":
        open_enc = [e for e in rec.get("Encounter", []) if e["status"] == "in-progress"]
        if not open_enc:
            return RedirectResponse("/?msg=No+current+admission+to+discharge", status_code=303)
        enc = open_enc[-1]
        enc["status"], enc["period"]["end"] = "finished", today
        enc["meta"]["lastUpdated"] = _now()
        etype = "hospital-discharge"
    else:
        return RedirectResponse("/?msg=Unknown+event", status_code=303)
    store.save_resource(nhs, enc)
    _audit("Riverside General Hospital", "Shared care record", f"Hospital {event} recorded", nhs, enc["reasonCode"][0]["text"])
    ok, detail = publisher.publish(etype, nhs, patient["generalPractitioner"][0]["display"], SRC + "shcr-riverside",
                                   f"Encounter/{enc['id']}", "")
    _audit("SPR", "Event publication", "Event published" if ok else "Event not published", nhs, detail)
    from urllib.parse import quote
    return RedirectResponse(f"/?msg={quote(('Recorded and ' if ok else 'Recorded, but not ') + 'published: ' + detail)}", status_code=303)
