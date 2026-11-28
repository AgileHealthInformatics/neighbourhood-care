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

from .data import (CONCEPT_MAP, DQ, ICD10, IS_A, LOCAL_DX, NHS_SYSTEM, SNOMED, SOURCES, SRC, build_store)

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
    if not STORE:
        STORE.update(build_store())
    yield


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

def annotate_condition(res: dict, gp_codes: set[str]) -> dict:
    """Apply concept mapping and data-quality flags at query time, as an SPR
    federating differently coded sources would need to."""
    res = copy.deepcopy(res)
    coding = res["code"]["coding"][0]
    tags = []
    if coding["system"] == ICD10:
        mapped = CONCEPT_MAP.get(coding["code"])
        if mapped:
            target, display, rel = mapped
            res["code"]["coding"].append({"system": SNOMED, "code": target, "display": display, "userSelected": False})
            if target in gp_codes or IS_A.get(target) in gp_codes:
                tags.append({"system": DQ, "code": "possible-duplicate",
                             "display": f"Possible duplicate of a GP-recorded condition. ICD-10 {coding['code']} maps to "
                                        f"SNOMED CT {target} ({rel})."})
            else:
                tags.append({"system": DQ, "code": "mapped-from-icd10",
                             "display": f"Mapped from ICD-10 {coding['code']} to SNOMED CT {target} ({rel})."})
        else:
            tags.append({"system": DQ, "code": "unmapped-code",
                         "display": f"ICD-10 {coding['code']} has no SNOMED CT mapping in this SPR."})
    elif coding["system"] == LOCAL_DX:
        tags.append({"system": DQ, "code": "unmapped-local-code",
                     "display": "Local hospital code with no national equivalent. Its meaning cannot be verified "
                                "outside the hospital."})
    elif coding["system"] == SNOMED and res["meta"]["source"] != SRC + "gp-connect":
        if coding["code"] not in gp_codes and IS_A.get(coding["code"]) not in gp_codes:
            tags.append({"system": DQ, "code": "not-in-gp-record",
                         "display": "Recorded in hospital. Not yet present in the GP record."})
    if tags:
        res["meta"]["tag"] = tags
    return res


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
    return templates.TemplateResponse(request, "console.html", {
        "patients": len(STORE), "counts": counts, "careplans": CAREPLANS, "audit": AUDIT[:120],
        "flags": flags, "concept_map": CONCEPT_MAP, "tiers": TIERS})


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
    _audit("Patient (simulated login)", "Patient view", "Patient contributed 'what matters to me'", nhs, text.strip()[:80])
    return RedirectResponse(f"/patient-view/{nhs}?saved=1", status_code=303)
