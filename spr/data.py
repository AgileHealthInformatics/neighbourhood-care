"""Synthetic content for the simulated Single Patient Record.

The SPR population is derived from the same deterministic synthetic population
as the neighbourhood application (so NHS numbers match), then enriched with
data the neighbourhood team does not hold: medicines from the GP record,
pathology and vaccinations from central stores, and admissions and diagnoses
from a regional shared care record. Some hospital diagnoses arrive coded in
ICD-10 or in a local hospital code, so that the semantic problems of a federated
record are visible rather than hidden.
"""
from __future__ import annotations

import random
from datetime import date, datetime, time, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

NHS_SYSTEM = "https://fhir.nhs.uk/Id/nhs-number"
SNOMED = "http://snomed.info/sct"
ICD10 = "http://hl7.org/fhir/sid/icd-10"
LOINC = "http://loinc.org"
LOCAL_DX = "https://riverside-general.example/fhir/CodeSystem/local-diagnosis"
DQ = "https://spr.example/CodeSystem/data-quality"

SRC = "https://spr.example/source/"
SOURCES = {
    SRC + "pds": "Personal Demographics Service",
    SRC + "gp-connect": "GP record (via GP Connect)",
    SRC + "shcr-riverside": "Riverside Shared Care Record (Riverside General Hospital)",
    SRC + "central-pathology": "SPR central pathology store",
    SRC + "central-vaccination": "SPR central vaccination store",
    SRC + "int-riverside": "Riverside INT (Neighbourhood Care Coordinator)",
    SRC + "patient": "Contributed by the patient",
}

# Illustrative ICD-10 to SNOMED CT map. Not the NHS England published map.
CONCEPT_MAP = {
    "I50.9": ("84114007", "Heart failure", "equivalent"),
    "E11.9": ("44054006", "Type 2 diabetes mellitus", "source is narrower than target"),
    "J44.9": ("13645005", "Chronic obstructive pulmonary disease", "equivalent"),
    "I48.9": ("49436004", "Atrial fibrillation", "source is broader than target"),
    "F03": ("52448006", "Dementia", "equivalent"),
    "I10": ("59621000", "Essential hypertension", "equivalent"),
    "I25.9": ("414545008", "Ischaemic heart disease", "source is narrower than target"),
    "N18.9": ("709044004", "Chronic kidney disease", "equivalent"),
}
ICD_DISPLAY = {
    "I50.9": "Heart failure, unspecified",
    "E11.9": "Type 2 diabetes mellitus without complications",
    "J44.9": "Chronic obstructive pulmonary disease, unspecified",
    "I48.9": "Atrial fibrillation and atrial flutter, unspecified",
    "F03": "Unspecified dementia",
    "I10": "Essential (primary) hypertension",
    "I25.9": "Chronic ischaemic heart disease, unspecified",
    "N18.9": "Chronic kidney disease, unspecified",
}
SNOMED_TO_ICD = {v[0]: k for k, v in CONCEPT_MAP.items()}
SNOMED_TO_ICD["38341003"] = "I10"  # GP codes the parent concept; hospital codes the child
# Minimal subsumption ("is a") knowledge that a terminology server would provide.
IS_A = {"59621000": "38341003", "433144002": "709044004", "26929004": "52448006"}

LOCAL_CODES = [
    ("RGH-DX-0457", "Frailty syndrome"),
    ("RGH-DX-0112", "Fall, mechanical, at home"),
    ("RGH-DX-0890", "Social admission, carer breakdown"),
]
HOSPITAL_NEW_DX = [("49436004", "Atrial fibrillation"), ("433144002", "Chronic kidney disease stage 3"),
                   ("84114007", "Heart failure")]

MEDS = {
    "44054006": [("Metformin 500mg modified-release tablets", "Two tablets once daily with the evening meal")],
    "38341003": [("Amlodipine 5mg tablets", "One tablet once daily")],
    "49436004": [("Apixaban 5mg tablets", "One tablet twice daily")],
    "84114007": [("Bisoprolol 2.5mg tablets", "One tablet once daily"), ("Furosemide 40mg tablets", "One tablet each morning")],
    "13645005": [("Tiotropium 2.5 micrograms/dose inhaler", "Two puffs once daily"),
                 ("Salbutamol 100 micrograms/dose inhaler", "One to two puffs when required")],
    "414545008": [("Atorvastatin 80mg tablets", "One tablet at night"), ("Aspirin 75mg dispersible tablets", "One tablet once daily")],
    "230690007": [("Clopidogrel 75mg tablets", "One tablet once daily"), ("Atorvastatin 80mg tablets", "One tablet at night")],
    "52448006": [("Donepezil 10mg tablets", "One tablet at night")],
    "26929004": [("Donepezil 10mg tablets", "One tablet at night")],
    "35489007": [("Sertraline 50mg tablets", "One tablet once daily")],
    "58214004": [("Aripiprazole 10mg tablets", "One tablet once daily")],
    "396275006": [("Paracetamol 500mg tablets", "Two tablets up to four times a day when required")],
    "49049000": [("Co-careldopa 25mg/100mg tablets", "One tablet three times daily")],
}


def _meta(source: str, last: datetime | date | None = None) -> dict:
    meta = {"source": source}
    if last:
        meta["lastUpdated"] = (last if isinstance(last, datetime) else datetime.combine(last, time(9))).isoformat()
    return meta


def _age(dob: date, today: date) -> int:
    return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))


def load_population() -> list[dict]:
    """Rebuild the shared synthetic population in memory and extract plain values."""
    from app import models as m
    from app.db import Base
    from app.seed import seed

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    people = []
    with Session(engine) as db:
        seed(db)
        for p in db.query(m.Patient).all():
            people.append({
                "nhs": p.nhs_number, "given": p.given_name, "family": p.family_name, "dob": p.date_of_birth,
                "sex": p.sex, "address": p.address, "postcode": p.postcode, "phone": p.phone,
                "practice": p.registered_practice.name, "nel": p.nel_admissions_12m, "efi": p.efi_category,
                "care_home": p.care_home, "eol": p.end_of_life,
                "conditions": [(c.snomed_code, c.display, c.onset_date) for c in p.conditions],
            })
    engine.dispose()
    return people


def build_record(person: dict, today: date | None = None) -> dict:
    today = today or date.today()
    rng = random.Random(int(person["nhs"]))
    nhs = person["nhs"]
    pid = f"spr-{nhs}"
    subject = {"reference": f"Patient/{pid}", "identifier": {"system": NHS_SYSTEM, "value": nhs},
               "display": f"{person['given']} {person['family']}"}
    age = _age(person["dob"], today)
    rec: dict[str, list] = {k: [] for k in ["Patient", "Condition", "MedicationStatement", "AllergyIntolerance",
                                             "Observation", "Immunization", "Encounter"]}
    n = 0

    def rid(prefix):
        nonlocal n
        n += 1
        return f"{prefix}-{nhs}-{n}"

    rec["Patient"].append({
        "resourceType": "Patient", "id": pid, "meta": _meta(SRC + "pds", today - timedelta(days=rng.randint(30, 400))),
        "identifier": [{"system": NHS_SYSTEM, "value": nhs}],
        "name": [{"use": "official", "family": person["family"], "given": [person["given"]]}],
        "gender": {"Female": "female", "Male": "male"}.get(person["sex"], "unknown"),
        "birthDate": person["dob"].isoformat(),
        "address": [{"use": "home", "text": person["address"], "postalCode": person["postcode"]}],
        "telecom": [{"system": "phone", "value": person["phone"]}],
        "generalPractitioner": [{"display": person["practice"]}],
    })

    gp_codes = {c[0] for c in person["conditions"]}

    def condition(code_system, code, display, source, onset, extra=None):
        res = {"resourceType": "Condition", "id": rid("cond"), "meta": _meta(source, onset),
               "clinicalStatus": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/condition-clinical", "code": "active"}]},
               "code": {"coding": [{"system": code_system, "code": code, "display": display}], "text": display},
               "subject": subject}
        if onset:
            res["recordedDate"] = onset.isoformat()
        if extra:
            res.update(extra)
        rec["Condition"].append(res)

    for code, display, onset in person["conditions"]:
        condition(SNOMED, code, display, SRC + "gp-connect", onset)

    admissions = []
    for i in range(person["nel"]):
        start = today - timedelta(days=rng.randint(10, 350))
        admissions.append(start)
    admissions.sort()

    if admissions:
        # The hospital records an existing GP condition in ICD-10: a likely duplicate.
        dup_candidates = [c for c in person["conditions"] if c[0] in SNOMED_TO_ICD]
        if dup_candidates and rng.random() < 0.75:
            code, _, _ = rng.choice(dup_candidates)
            icd = SNOMED_TO_ICD[code]
            condition(ICD10, icd, ICD_DISPLAY[icd], SRC + "shcr-riverside", admissions[-1])
        # A new diagnosis made in hospital that has not reached the neighbourhood team.
        new = [d for d in HOSPITAL_NEW_DX if d[0] not in gp_codes and IS_A.get(d[0]) not in gp_codes]
        if new and rng.random() < 0.45:
            code, display = rng.choice(new)
            condition(SNOMED, code, display, SRC + "shcr-riverside", admissions[-1])
        # A local hospital code that nobody outside the hospital can interpret.
        if rng.random() < 0.35:
            code, display = rng.choice(LOCAL_CODES)
            condition(LOCAL_DX, code, display, SRC + "shcr-riverside", admissions[0])

    seen = set()
    for code, _, onset in person["conditions"]:
        for name, dose in MEDS.get(code, []):
            if name in seen:
                continue
            seen.add(name)
            rec["MedicationStatement"].append({
                "resourceType": "MedicationStatement", "id": rid("med"),
                "meta": _meta(SRC + "gp-connect", today - timedelta(days=rng.randint(5, 120))),
                "status": "active", "medicationCodeableConcept": {"text": name},
                "subject": subject, "dosage": [{"text": dose}],
                "effectivePeriod": {"start": (onset or today - timedelta(days=400)).isoformat()},
            })

    if rng.random() < 0.2:
        rec["AllergyIntolerance"].append({
            "resourceType": "AllergyIntolerance", "id": rid("alg"), "meta": _meta(SRC + "gp-connect"),
            "clinicalStatus": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/allergyintolerance-clinical", "code": "active"}]},
            "code": {"coding": [{"system": SNOMED, "code": "91936005", "display": "Allergy to penicillin"}], "text": "Allergy to penicillin"},
            "reaction": [{"description": "Widespread rash"}], "patient": subject})
    else:
        rec["AllergyIntolerance"].append({
            "resourceType": "AllergyIntolerance", "id": rid("alg"), "meta": _meta(SRC + "gp-connect"),
            "code": {"coding": [{"system": SNOMED, "code": "409137002", "display": "No known drug allergy"}], "text": "No known drug allergy"},
            "patient": subject})

    def obs(loinc, display, value, unit, when):
        rec["Observation"].append({
            "resourceType": "Observation", "id": rid("obs"), "meta": _meta(SRC + "central-pathology", when),
            "status": "final",
            "category": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/observation-category", "code": "laboratory"}]}],
            "code": {"coding": [{"system": LOINC, "code": loinc, "display": display}], "text": display},
            "subject": subject, "effectiveDateTime": datetime.combine(when, time(9, 30)).isoformat(),
            "valueQuantity": {"value": value, "unit": unit}})

    if "44054006" in gp_codes:
        base = rng.randint(50, 72)
        for months, drift in ((11, 4), (6, 2), (1, 0)):
            obs("4548-4", "HbA1c", base + drift + rng.randint(-3, 3), "mmol/mol", today - timedelta(days=30 * months + rng.randint(0, 9)))
    if "709044004" in gp_codes or age >= 75:
        base = rng.randint(32, 62)
        for months, drift in ((8, 5), (2, 0)):
            obs("33914-3", "eGFR", base + drift, "mL/min/1.73m2", today - timedelta(days=30 * months + rng.randint(0, 9)))
    if "84114007" in gp_codes:
        obs("33762-6", "NT-proBNP", rng.randint(900, 3600), "ng/L", today - timedelta(days=rng.randint(20, 90)))

    def imm(name, when):
        if when < today:
            rec["Immunization"].append({
                "resourceType": "Immunization", "id": rid("imm"), "meta": _meta(SRC + "central-vaccination", when),
                "status": "completed", "vaccineCode": {"text": name}, "patient": subject,
                "occurrenceDateTime": when.isoformat()})

    season = today.year if today.month >= 9 else today.year - 1
    if age >= 65 and rng.random() < 0.85:
        imm("Influenza vaccine (seasonal)", date(season, 10, 1) + timedelta(days=rng.randint(0, 40)))
    if age >= 66 and rng.random() < 0.8:
        imm("Pneumococcal polysaccharide vaccine", person["dob"] + timedelta(days=365 * 65 + rng.randint(30, 300)))
    if (age >= 75 or person["care_home"]) and rng.random() < 0.8:
        imm("COVID-19 vaccine (autumn booster)", date(season, 10, 1) + timedelta(days=rng.randint(0, 50)))

    codes = gp_codes
    for start in admissions:
        if "13645005" in codes:
            reason = "Infective exacerbation of COPD"
        elif "84114007" in codes:
            reason = "Decompensated heart failure"
        elif codes & {"52448006", "26929004"}:
            reason = "Delirium secondary to urinary tract infection"
        elif person["efi"] in ("Moderate", "Severe"):
            reason = "Fall at home with head injury"
        else:
            reason = "Lower respiratory tract infection"
        los = rng.randint(1, 12)
        rec["Encounter"].append({
            "resourceType": "Encounter", "id": rid("enc"), "meta": _meta(SRC + "shcr-riverside", start + timedelta(days=los)),
            "status": "finished",
            "class": {"system": "http://terminology.hl7.org/CodeSystem/v3-ActCode", "code": "IMP", "display": "inpatient encounter"},
            "type": [{"text": "Emergency admission"}], "subject": subject,
            "period": {"start": start.isoformat(), "end": (start + timedelta(days=los)).isoformat()},
            "reasonCode": [{"text": reason}], "serviceProvider": {"display": "Riverside General Hospital"}})
    return rec


def build_store() -> dict[str, dict]:
    return {p["nhs"]: build_record(p) for p in load_population()}
