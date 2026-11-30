"""Client for the Single Patient Record.

The neighbourhood application treats the SPR as the source of the clinical
picture (conditions, medicines, results, vaccinations, admissions) and keeps
locally only what no source system holds: who is in the care team, referrals,
tasks and MDT decisions. The personalised care plan is authored here and
published to the SPR so the person, and every other service, can see it.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

import httpx

from . import models as m
from .fhir import _GOAL_STATUS

SPR_BASE_URL = os.getenv("SPR_BASE_URL", "").rstrip("/")
SPR_PUBLIC_URL = os.getenv("SPR_PUBLIC_URL", SPR_BASE_URL).rstrip("/")
NHS_SYSTEM = "https://fhir.nhs.uk/Id/nhs-number"
SNOMED = "http://snomed.info/sct"
ICD10 = "http://hl7.org/fhir/sid/icd-10"
CAREPLAN_ID_SYSTEM = "https://riverside-int.example/Id/care-plan"

SOURCE_LABELS = {
    "https://spr.example/source/pds": ("PDS", "Personal Demographics Service"),
    "https://spr.example/source/gp-connect": ("GP", "GP record (via GP Connect)"),
    "https://spr.example/source/shcr-riverside": ("ShCR", "Riverside Shared Care Record (hospital)"),
    "https://spr.example/source/central-pathology": ("Path", "SPR central pathology store"),
    "https://spr.example/source/central-vaccination": ("Vacc", "SPR central vaccination store"),
    "https://spr.example/source/int-riverside": ("INT", "Riverside INT"),
    "https://spr.example/source/patient": ("Patient", "Contributed by the patient"),
}

_client: Optional[httpx.Client] = None


def enabled() -> bool:
    return bool(SPR_BASE_URL) or _client is not None


def set_client(client: Optional[httpx.Client]) -> None:
    """Inject a client (used by the tests to talk to the SPR in-process)."""
    global _client
    _client = client


def client() -> httpx.Client:
    global _client
    if _client is None:
        _client = httpx.Client(base_url=SPR_BASE_URL, timeout=4.0)
    return _client


def tier_for(user: m.Practitioner) -> str:
    """Stand-in for deriving an SPR access tier from national RBAC codes."""
    if user.team.sector == "Local authority":
        return "care"
    if user.team.team_type == "Social prescribing":
        return "support"
    return "clinical"


def _headers(user: m.Practitioner, basis: str) -> dict:
    h = {"X-SPR-User": f"{user.name}, {user.role}", "X-SPR-Org": user.team.name,
         "X-SPR-Role-Tier": tier_for(user), "X-SPR-Legitimate-Relationship": basis,
         "Accept": "application/fhir+json"}
    if basis.startswith("Break-glass"):
        h["X-SPR-Break-Glass"] = "true"
    return h


@dataclass
class SprView:
    ok: bool
    error: str = ""
    tier: str = ""
    fetched_at: Optional[datetime] = None
    conditions: list = field(default_factory=list)
    medicines: list = field(default_factory=list)
    results: list = field(default_factory=list)
    immunisations: list = field(default_factory=list)
    admissions: list = field(default_factory=list)
    allergies: list = field(default_factory=list)
    withheld: str = ""
    care_plan: Optional[dict] = None
    not_in_neighbourhood: list = field(default_factory=list)
    patient_notes: list = field(default_factory=list)
    source_counts: dict = field(default_factory=dict)
    semantic_limited: int = 0


def _src(res: dict) -> tuple[str, str]:
    return SOURCE_LABELS.get(res.get("meta", {}).get("source", ""), ("?", "Unknown source"))


EXT_MAPPING = "https://spr.example/StructureDefinition/semantic-mapping"
EXT_ASSESSMENT = "https://spr.example/StructureDefinition/semantic-assessment"
SEMANTIC_LIMIT_FLAGS = {"terminology-unavailable", "translation-not-assessed", "duplicate-status-unknown",
                        "validation-not-assessed", "terminology-version-mismatch", "cached-translation"}


def _ext_values(res: dict, url: str) -> Optional[dict]:
    for e in res.get("extension", []):
        if e.get("url") == url:
            return {x["url"]: next(v for k, v in x.items() if k.startswith("value")) for x in e.get("extension", [])}
    return None


def p_reconciliations(p: m.Patient) -> list:
    from sqlalchemy.orm import object_session
    s = object_session(p)
    if s is None:
        return []
    from sqlalchemy import select
    return list(s.scalars(select(m.ConditionReconciliation).where(m.ConditionReconciliation.patient_id == p.id)))


def condition_item(res: dict) -> dict:
    """Flatten an SPR Condition. The original coding is authoritative; a national code, if any, is either the
    native SNOMED CT code or the mapping target recorded with its provenance in the semantic-mapping extension."""
    primary = res["code"]["coding"][0]
    system = {SNOMED: "SNOMED CT", ICD10: "ICD-10"}.get(primary["system"], "Local code")
    mapping = _ext_values(res, EXT_MAPPING)
    assessment = _ext_values(res, EXT_ASSESSMENT) or {}
    if primary["system"] == SNOMED:
        snomed, snomed_display = primary["code"], primary.get("display")
    elif mapping:
        snomed, snomed_display = mapping["target"]["code"], mapping["target"].get("display")
    else:
        snomed = snomed_display = None
    short, long = _src(res)
    return {"id": res["id"], "display": res["code"].get("text", primary.get("display")), "system": system,
            "system_url": primary["system"], "code": primary["code"], "original_display": primary.get("display"),
            "snomed": snomed, "snomed_display": snomed_display, "mapping": mapping,
            "duplicate": assessment.get("outcome"), "source": short, "source_long": long,
            "hospital": res.get("meta", {}).get("source", "") != "https://spr.example/source/gp-connect",
            "date": res.get("recordedDate", ""), "flags": [(t["code"], t["display"]) for t in res.get("meta", {}).get("tag", [])]}


def get_condition(user: m.Practitioner, p: m.Patient, basis: str, rid: str) -> tuple[Optional[dict], str]:
    """Retrieve one source diagnosis from the SPR, so a reconciliation acts on what the SPR holds rather than on
    a code and display submitted by a browser."""
    try:
        r = client().get(f"/fhir/Condition/{rid}", headers=_headers(user, basis))
    except httpx.HTTPError as exc:
        return None, f"SPR unavailable ({exc.__class__.__name__})."
    if r.status_code != 200:
        return None, f"The SPR did not return Condition/{rid} (HTTP {r.status_code})."
    res = r.json()
    if res.get("subject", {}).get("identifier", {}).get("value", "").replace(" ", "") != p.nhs_number:
        return None, "The source diagnosis does not belong to this person."
    return res, ""


def fetch(user: m.Practitioner, p: m.Patient, basis: str) -> SprView:
    try:
        r = client().get("/fhir/Patient/$summary", params={"identifier": f"{NHS_SYSTEM}|{p.nhs_number}"},
                         headers=_headers(user, basis))
    except httpx.HTTPError as exc:
        return SprView(ok=False, error=f"SPR unavailable ({exc.__class__.__name__}). Showing neighbourhood data only.")
    if r.status_code == 404:
        return SprView(ok=False, error="No SPR record found for this NHS number (not traced or not yet connected).")
    if r.status_code != 200:
        detail = r.json().get("issue", [{}])[0].get("diagnostics", r.text[:120]) if r.headers.get("content-type", "").endswith("json") else r.text[:120]
        return SprView(ok=False, error=f"SPR refused the request: {detail}")

    v = SprView(ok=True, tier=tier_for(user), fetched_at=datetime.now().replace(microsecond=0))
    local_codes = {c.snomed_code for c in p.conditions}
    adopted = {r.source_resource_id for r in p_reconciliations(p) if r.status == "Adopted"}
    for e in r.json().get("entry", []):
        res = e["resource"]
        rt = res["resourceType"]
        short, long = _src(res)
        if rt != "OperationOutcome":
            v.source_counts[long] = v.source_counts.get(long, 0) + 1
        if rt == "Condition":
            item = condition_item(res)
            v.conditions.append(item)
            if item["flags"] and any(f[0] in SEMANTIC_LIMIT_FLAGS for f in item["flags"]):
                v.semantic_limited += 1
            dup = item["duplicate"] == "possible-duplicate"
            if item["hospital"] and not dup and (item["snomed"] is None or item["snomed"] not in local_codes) \
                    and item["id"] not in adopted:
                v.not_in_neighbourhood.append(item)
        elif rt == "MedicationStatement":
            v.medicines.append({"name": res["medicationCodeableConcept"]["text"], "dose": res.get("dosage", [{}])[0].get("text", ""),
                                "source": short})
        elif rt == "Observation":
            v.results.append({"name": res["code"]["text"], "value": res["valueQuantity"]["value"],
                              "unit": res["valueQuantity"]["unit"], "date": res["effectiveDateTime"][:10], "source": short})
        elif rt == "Immunization":
            v.immunisations.append({"name": res["vaccineCode"]["text"], "date": res["occurrenceDateTime"][:10], "source": short})
        elif rt == "Encounter":
            v.admissions.append({"reason": res["reasonCode"][0]["text"], "start": res["period"]["start"],
                                 "end": res["period"].get("end", ""), "where": res.get("serviceProvider", {}).get("display", ""),
                                 "source": short})
        elif rt == "AllergyIntolerance":
            v.allergies.append({"name": res["code"]["text"], "source": short})
        elif rt == "CarePlan":
            v.care_plan = res
            v.patient_notes = [nt for nt in res.get("note", []) if nt.get("authorReference", {}).get("type") == "Patient"]
        elif rt == "OperationOutcome":
            for issue in res.get("issue", []):
                if issue.get("code") == "suppressed":
                    v.withheld = issue["diagnostics"]
    # group results: latest first, with the previous value for trend
    by_test: dict[str, list] = {}
    for o in sorted(v.results, key=lambda x: x["date"], reverse=True):
        by_test.setdefault(o["name"], []).append(o)
    v.results = [{"name": k, "latest": vals[0], "previous": vals[1] if len(vals) > 1 else None, "count": len(vals)}
                 for k, vals in by_test.items()]
    v.admissions.sort(key=lambda a: a["start"], reverse=True)
    v.immunisations.sort(key=lambda a: a["date"], reverse=True)
    return v


def pending_patient_update(view: SprView, cp: Optional[m.CarePlan]) -> Optional[dict]:
    """The latest 'what matters to me' contributed by the patient that the team has not yet adopted."""
    if not view.ok or not view.patient_notes:
        return None
    # Stable sort: on a timestamp tie the note added last (latest in the list) wins.
    latest = sorted(view.patient_notes, key=lambda n: n.get("time", ""))[-1]
    if cp and cp.what_matters.strip() == latest["text"].strip():
        return None
    # Timestamps are second-resolution: on a tie, show the contribution rather than risk hiding the patient's voice.
    if cp and cp.updated_at and latest.get("time", "") < cp.updated_at.isoformat():
        return None
    return latest


def care_plan_resource(p: m.Patient) -> dict:
    cp = p.care_plan
    goals = []
    for g in cp.goals:
        lifecycle, achievement = _GOAL_STATUS.get(g.status, ("active", "in-progress"))
        goals.append({"resourceType": "Goal", "id": f"goal-{g.id}", "lifecycleStatus": lifecycle,
                      **({"achievementStatus": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/goal-achievement",
                                                            "code": achievement}]}} if achievement else {}),
                      "description": {"text": g.description},
                      "subject": {"identifier": {"system": NHS_SYSTEM, "value": p.nhs_number}},
                      **({"target": [{"dueDate": g.target_date.isoformat()}]} if g.target_date else {}),
                      "note": [{"text": f"Led by {g.owner_team.name}"}]})
    return {
        "resourceType": "CarePlan", "id": f"pcsp-{p.nhs_number}",
        "identifier": [{"system": CAREPLAN_ID_SYSTEM, "value": str(cp.id)}],
        "status": "active" if cp.status == "Agreed" else "draft", "intent": "plan",
        "title": "Personalised care and support plan",
        "subject": {"identifier": {"system": NHS_SYSTEM, "value": p.nhs_number},
                    "display": f"{p.given_name} {p.family_name}"},
        "description": cp.what_matters,
        "period": {**({"start": cp.agreed_date.isoformat()} if cp.agreed_date else {}),
                   **({"end": cp.review_date.isoformat()} if cp.review_date else {})},
        "author": {"display": f"{p.neighbourhood.name} integrated neighbourhood team"},
        "contributor": [{"display": f"{i.team.name} ({i.role})"} for i in p.involvements if i.status == "Active"],
        "contained": goals,
        "goal": [{"reference": f"#{g['id']}"} for g in goals],
        "note": [{"text": f"Advance care plan: {'yes' if cp.advance_care_plan else 'no'}; ReSPECT form: "
                          f"{'yes' if cp.respect_form else 'no'}"
                          + (f"; preferred place of death: {cp.preferred_place_of_death}" if cp.preferred_place_of_death else "")}],
    }


def publish(user: m.Practitioner, p: m.Patient, basis: str) -> tuple[bool, str]:
    if not p.care_plan:
        return False, "There is no care plan to publish."
    body = care_plan_resource(p)
    try:
        r = client().put(f"/fhir/CarePlan/{body['id']}", json=body,
                         headers={**_headers(user, basis), "Content-Type": "application/fhir+json"})
    except httpx.HTTPError as exc:
        return False, f"SPR unavailable ({exc.__class__.__name__}). The plan is saved locally and can be published later."
    if r.status_code in (200, 201):
        res = r.json()
        p.care_plan.spr_version = int(res["meta"]["versionId"])
        p.care_plan.spr_published_at = datetime.now().replace(microsecond=0)
        return True, f"Published to the SPR as version {res['meta']['versionId']}."
    detail = r.json().get("issue", [{}])[0].get("diagnostics", "") if r.headers.get("content-type", "").endswith("json") else ""
    return False, f"SPR did not accept the plan: {detail or r.status_code}"
