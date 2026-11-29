"""FHIR R4 export shaped towards HL7 UK Core.

This is an illustrative projection of the internal model, not a conformant
implementation: profiles are declared but resources have not been validated
against the UK Core IG. It exists to show that the neighbourhood record can be
expressed in the national interoperability vocabulary from day one.
"""
from __future__ import annotations

from datetime import datetime

from . import models as m

UKCORE = "https://fhir.hl7.org.uk/StructureDefinition/"
NHS_NUMBER_SYSTEM = "https://fhir.nhs.uk/Id/nhs-number"
SNOMED = "http://snomed.info/sct"

# "Not started" has no goal-achievement code: use lifecycle "planned" and omit achievementStatus (see NHC-VM-03).
_GOAL_STATUS = {"Not started": ("planned", None), "In progress": ("active", "in-progress"),
                "Achieved": ("completed", "achieved")}
_REF_STATUS = {"Pending": "active", "Accepted": "active", "Declined": "revoked", "Completed": "completed"}
_PRIORITY = {"Routine": "routine", "Soon": "urgent", "Urgent": "asap"}


def _org(team: m.CareTeam) -> dict:
    return {"display": f"{team.name} ({team.organisation})"}


def patient_bundle(p: m.Patient, base_url: str) -> dict:
    base = base_url.rstrip("/") + "/fhir"
    pref = {"reference": f"Patient/pat-{p.id}", "display": f"{p.given_name} {p.family_name}"}
    entries: list[dict] = []

    def add(resource: dict) -> None:
        entries.append({"fullUrl": f"{base}/{resource['resourceType']}/{resource['id']}",
                        "resource": resource, "search": {"mode": "match" if resource["resourceType"] == "Patient" else "include"}})

    add({
        "resourceType": "Patient", "id": f"pat-{p.id}",
        "meta": {"profile": [UKCORE + "UKCore-Patient"]},
        "identifier": [{"system": NHS_NUMBER_SYSTEM, "value": p.nhs_number}],
        "name": [{"use": "official", "family": p.family_name, "given": [p.given_name]}],
        "gender": {"Female": "female", "Male": "male"}.get(p.sex, "unknown"),
        "birthDate": p.date_of_birth.isoformat(),
        "telecom": [{"system": "phone", "value": p.phone, "use": "home"}] if p.phone else [],
        "address": [{"use": "home", "text": p.address, "postalCode": p.postcode}],
        "generalPractitioner": [_org(p.registered_practice)],
    })

    for c in p.conditions:
        add({
            "resourceType": "Condition", "id": f"cond-{c.id}",
            "meta": {"profile": [UKCORE + "UKCore-Condition"]},
            "clinicalStatus": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/condition-clinical", "code": "active"}]},
            "verificationStatus": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/condition-ver-status", "code": "confirmed"}]},
            "category": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/condition-category", "code": "problem-list-item"}]}],
            "code": {"coding": [{"system": SNOMED, "code": c.snomed_code, "display": c.display}], "text": c.display},
            "subject": pref,
            **({"onsetDateTime": c.onset_date.isoformat()} if c.onset_date else {}),
        })

    care_team_id = f"ct-{p.id}"
    add({
        "resourceType": "CareTeam", "id": care_team_id,
        "status": "active", "name": "Integrated neighbourhood team", "subject": pref,
        "participant": [
            {"role": [{"text": inv.role}], "member": _org(inv.team),
             "period": {"start": inv.start_date.isoformat(), **({"end": inv.end_date.isoformat()} if inv.end_date else {})}}
            for inv in p.involvements if inv.status == "Active"
        ] + ([{"role": [{"text": "Lead professional"}],
               "member": {"display": f"{p.lead_practitioner.name}, {p.lead_practitioner.role}"}}]
             if p.lead_practitioner else []),
    })

    cp = p.care_plan
    if cp:
        goal_refs = []
        for g in cp.goals:
            lifecycle, achievement = _GOAL_STATUS.get(g.status, ("active", "in-progress"))
            add({
                "resourceType": "Goal", "id": f"goal-{g.id}",
                "lifecycleStatus": lifecycle,
                **({"achievementStatus": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/goal-achievement",
                                                      "code": achievement}]}} if achievement else {}),
                "description": {"text": g.description}, "subject": pref,
                **({"target": [{"dueDate": g.target_date.isoformat()}]} if g.target_date else {}),
                "note": [{"text": f"Owning team: {g.owner_team.name}"}],
            })
            goal_refs.append({"reference": f"Goal/goal-{g.id}"})
        add({
            "resourceType": "CarePlan", "id": f"cp-{cp.id}",
            "status": "active" if cp.status == "Agreed" else "draft", "intent": "plan",
            "title": "Personalised care and support plan", "subject": pref,
            "description": cp.what_matters,
            "period": {**({"start": cp.agreed_date.isoformat()} if cp.agreed_date else {}),
                       **({"end": cp.review_date.isoformat()} if cp.review_date else {})},
            "careTeam": [{"reference": f"CareTeam/{care_team_id}"}],
            "goal": goal_refs,
            "note": [{"text": f"What matters to me: {cp.what_matters}"},
                     {"text": f"Advance care plan: {'yes' if cp.advance_care_plan else 'no'}; "
                              f"ReSPECT form: {'yes' if cp.respect_form else 'no'}"
                              + (f"; preferred place of death: {cp.preferred_place_of_death}" if cp.preferred_place_of_death else "")}],
        })

    for r in p.referrals:
        add({
            "resourceType": "ServiceRequest", "id": f"ref-{r.id}",
            "meta": {"profile": [UKCORE + "UKCore-ServiceRequest"]},
            "status": _REF_STATUS[r.status], "intent": "order", "priority": _PRIORITY[r.urgency],
            "code": {"text": f"Referral to {r.to_team.team_type.lower()}"},
            "subject": pref, "authoredOn": r.created_at.isoformat(),
            "requester": _org(r.from_team), "performer": [_org(r.to_team)],
            "reasonCode": [{"text": r.reason}],
        })

    for t in p.tasks:
        add({
            "resourceType": "Task", "id": f"task-{t.id}",
            "status": "completed" if t.status == "Done" else "ready", "intent": "order",
            "description": t.title, "for": pref, "authoredOn": t.created_at.isoformat(),
            "owner": {"display": t.assignee.name if t.assignee else t.team.name},
            **({"restriction": {"period": {"end": t.due_date.isoformat()}}} if t.due_date else {}),
        })

    return {
        "resourceType": "Bundle", "type": "searchset",
        "timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
        "total": 1, "entry": entries,
    }


def describe(resource: dict) -> str:
    """One-line human summary of a resource for the in-app bundle viewer."""
    rt = resource.get("resourceType")
    if rt == "Patient":
        name = resource.get("name", [{}])[0]
        return f"{' '.join(name.get('given', []))} {name.get('family', '')}".strip()
    if rt == "Condition":
        coding = resource.get("code", {}).get("coding", [{}])[0]
        return f"{coding.get('display', '')} (SNOMED CT {coding.get('code', '')})"
    if rt == "CareTeam":
        return f"{len(resource.get('participant', []))} participants"
    if rt == "CarePlan":
        return f"{resource.get('title', 'Care plan')}, status {resource.get('status')}"
    if rt == "Goal":
        return f"{resource.get('description', {}).get('text', '')} ({resource.get('lifecycleStatus')})"
    if rt == "ServiceRequest":
        return f"Referral to {resource.get('performer', [{}])[0].get('display', '')} ({resource.get('status')})"
    if rt == "Task":
        return f"{resource.get('description', '')} ({resource.get('status')})"
    return ""
