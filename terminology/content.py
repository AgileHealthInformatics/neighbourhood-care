"""Terminology content served by the simulated terminology service.

The SNOMED CT content is a small illustrative subset with a simplified,
single-parent hierarchy. SNOMED CT is polyhierarchical (diabetes mellitus also
sits under disorders of the endocrine system, for example); only the parents
needed to demonstrate subsumption and value set expansion are included. This is
not a SNOMED CT release. In England the authoritative source is the NHS England
Terminology Server.
"""
from __future__ import annotations

import os

SNOMED = "http://snomed.info/sct"
ICD10 = "http://hl7.org/fhir/sid/icd-10"
LOINC = "http://loinc.org"
LOCAL_DX = "https://riverside-general.example/fhir/CodeSystem/local-diagnosis"
BASE = "https://terminology.riverside-int.example/fhir"

# code -> (display, parents)
SNOMED_CONCEPTS: dict[str, tuple[str, list[str]]] = {
    "404684003": ("Clinical finding", []),
    "64572001": ("Disease", ["404684003"]),
    "49601007": ("Disorder of cardiovascular system", ["64572001"]),
    "56265001": ("Heart disease", ["49601007"]),
    "84114007": ("Heart failure", ["56265001"]),
    "698247007": ("Cardiac arrhythmia", ["56265001"]),
    "49436004": ("Atrial fibrillation", ["698247007"]),
    "414545008": ("Ischaemic heart disease", ["56265001"]),
    "38341003": ("Hypertensive disorder", ["49601007"]),
    "59621000": ("Essential hypertension", ["38341003"]),
    "62914000": ("Cerebrovascular disease", ["49601007"]),
    "230690007": ("Cerebrovascular accident", ["62914000"]),
    "73211009": ("Diabetes mellitus", ["64572001"]),
    "44054006": ("Type 2 diabetes mellitus", ["73211009"]),
    "50043002": ("Disorder of respiratory system", ["64572001"]),
    "13645005": ("Chronic obstructive pulmonary disease", ["50043002"]),
    "74732009": ("Mental disorder", ["64572001"]),
    "52448006": ("Dementia", ["74732009"]),
    "26929004": ("Alzheimer's disease", ["52448006"]),
    "35489007": ("Depressive disorder", ["74732009"]),
    "58214004": ("Schizophrenia", ["74732009"]),
    "90708001": ("Kidney disease", ["64572001"]),
    "709044004": ("Chronic kidney disease", ["90708001"]),
    "433144002": ("Chronic kidney disease stage 3", ["709044004"]),
    "928000": ("Disorder of musculoskeletal system", ["64572001"]),
    "396275006": ("Osteoarthritis", ["928000"]),
    "118940003": ("Disorder of nervous system", ["64572001"]),
    "49049000": ("Parkinson's disease", ["118940003"]),
    "248279007": ("Frailty", ["404684003"]),
    "91936005": ("Allergy to penicillin", ["404684003"]),
    "409137002": ("No known drug allergy", ["404684003"]),
    "1423641000000104": ("Electronic Frailty Index 2 score", ["404684003"]),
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

LOINC_CODES = {"4548-4": "HbA1c", "33914-3": "eGFR (MDRD)", "33762-6": "NT-proBNP"}

LOCAL_CODES = [
    ("RGH-DX-0457", "Frailty syndrome"),
    ("RGH-DX-0112", "Fall, mechanical, at home"),
    ("RGH-DX-0890", "Social admission, carer breakdown"),
]

# Illustrative ICD-10 to SNOMED CT map, expressed from the source's point of view.
# Not the NHS England published map.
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
# FHIR R4 ConceptMap equivalence is read from target to source.
_R4 = {"equivalent": "equivalent", "source is narrower than target": "wider", "source is broader than target": "narrower"}

# --------------------------------------------------------------------------- releases
# Two versioned releases of the illustrative content, so that semantic change can be
# demonstrated while the service stays available. Only the local hospital concept map
# and two added SNOMED CT concepts differ. Source records never change; derived mappings
# and classifications carry the release they were produced under.
RELEASES = {
    "2026.1": {
        "label": "Release 2026.1 (October 2026)",
        "versions": {"snomed": "20261001", "icd10": "2019", "loinc": "2.78", "local": "1",
                     "icd10-to-snomed": "1.0.0", "riverside-general-to-snomed": "1.0.0", "valuesets": "2026.1"},
        "added_concepts": {},
        "local_map": {"RGH-DX-0457": ("248279007", "Frailty", "equivalent", "")},
        "notes": "Baseline release.",
    },
    "2026.2": {
        "label": "Release 2026.2 (April 2027)",
        "versions": {"snomed": "20270401", "icd10": "2019", "loinc": "2.78", "local": "1",
                     "icd10-to-snomed": "1.0.0", "riverside-general-to-snomed": "2.0.0", "valuesets": "2026.2"},
        "added_concepts": {"272379006": ("Event", []), "1912002": ("Fall", ["272379006"])},
        "local_map": {
            "RGH-DX-0457": ("248279007", "Frailty", "inexact",
                            "Hospital clarified that 'frailty syndrome' is also used for falls risk. Downgraded from "
                            "equivalent pending clinical review."),
            "RGH-DX-0112": ("1912002", "Fall", "equivalent", "National concept agreed with the hospital."),
        },
        "notes": "Local map 2.0.0: one mapping downgraded to inexact, one new equivalent mapping.",
    },
}
_BASE_CONCEPTS = dict(SNOMED_CONCEPTS)
RELEASE = ""
LOCAL_MAP: dict[str, tuple[str, str, str, str]] = {}  # updated in place by set_release()
VERSIONS: dict[str, str] = {}


def set_release(release: str) -> None:
    """Switch the served content to a release. Dicts are updated in place so importers see the change."""
    global RELEASE
    if release not in RELEASES:
        raise KeyError(f"Unknown release {release}")
    RELEASE = release
    rel = RELEASES[release]
    SNOMED_CONCEPTS.clear()
    SNOMED_CONCEPTS.update(_BASE_CONCEPTS)
    SNOMED_CONCEPTS.update(rel["added_concepts"])
    LOCAL_MAP.clear()
    LOCAL_MAP.update(rel["local_map"])
    VERSIONS.clear()
    VERSIONS.update(rel["versions"])


set_release(os.getenv("TERMINOLOGY_RELEASE", "2026.1"))


def code_systems() -> list[dict]:
    def cs(id_, url, name, title, concepts, content="fragment", hierarchy=False, version=""):
        out = {"resourceType": "CodeSystem", "id": id_, "url": url, "version": version, "name": name, "title": title, "status": "active",
               "content": content, "count": len(concepts),
               "concept": [{"code": c, "display": d} for c, d in concepts]}
        if hierarchy:
            out["hierarchyMeaning"] = "is-a"
        return out
    return [
        cs("snomed-subset", SNOMED, "SNOMEDCTSubset", "SNOMED CT (illustrative subset, simplified hierarchy)",
           [(c, v[0]) for c, v in SNOMED_CONCEPTS.items()], hierarchy=True, version=VERSIONS["snomed"]),
        cs("icd10-subset", ICD10, "ICD10Subset", "ICD-10 (subset)", list(ICD_DISPLAY.items()), version=VERSIONS["icd10"]),
        cs("loinc-subset", LOINC, "LOINCSubset", "LOINC (subset)", list(LOINC_CODES.items()), version=VERSIONS["loinc"]),
        cs("riverside-general-local", LOCAL_DX, "RiversideGeneralLocalDiagnosis",
           "Riverside General Hospital local diagnosis codes", LOCAL_CODES, content="complete", version=VERSIONS["local"]),
    ]


def _isa_vs(id_, title, root, exclude=None, description=""):
    inc = [{"system": SNOMED, "filter": [{"property": "concept", "op": "is-a", "value": root}]}]
    compose = {"include": inc}
    if exclude:
        compose["exclude"] = [{"system": SNOMED, "filter": [{"property": "concept", "op": "is-a", "value": exclude}]}]
    return {"resourceType": "ValueSet", "id": id_, "url": f"{BASE}/ValueSet/{id_}", "version": VERSIONS["valuesets"],
            "name": id_.replace("-", "_"),
            "title": title, "status": "active", "description": description, "compose": compose}


CONDITION_GROUP_VALUESETS = [
    ("Dementia", "condition-group-dementia"),
    ("CVD", "condition-group-cvd"),
    ("Diabetes", "condition-group-diabetes"),
    ("COPD", "condition-group-copd"),
    ("Mental health", "condition-group-mental-health"),
]


def value_sets() -> list[dict]:
    groups = [
        _isa_vs("condition-group-cvd", "Cardiovascular disease", "49601007",
                description="Priority condition group: CVD (Neighbourhood Health Framework, Goal 1)."),
        _isa_vs("condition-group-diabetes", "Diabetes", "73211009", description="Priority condition group: diabetes."),
        _isa_vs("condition-group-copd", "COPD", "13645005", description="Priority condition group: COPD."),
        _isa_vs("condition-group-dementia", "Dementia", "52448006", description="Priority condition group: dementia."),
        _isa_vs("condition-group-mental-health", "Mental health conditions", "74732009", exclude="52448006",
                description="Priority condition group: mental health, excluding dementia, which is its own group."),
    ]
    priority = {"resourceType": "ValueSet", "id": "priority-long-term-conditions",
                "url": f"{BASE}/ValueSet/priority-long-term-conditions", "version": VERSIONS["valuesets"],
                "name": "priority_long_term_conditions",
                "title": "Priority long-term conditions", "status": "active",
                "description": "Union of the five priority condition groups.",
                "compose": {"include": [{"valueSet": [g["url"] for g in groups]}]}}
    return groups + [priority]


def concept_maps() -> list[dict]:
    icd = {"resourceType": "ConceptMap", "id": "icd10-to-snomed", "url": f"{BASE}/ConceptMap/icd10-to-snomed",
           "version": VERSIONS["icd10-to-snomed"],
           "name": "ICD10ToSNOMED", "title": "ICD-10 to SNOMED CT (illustrative)", "status": "active",
           "description": "Illustrative only; not the NHS England published map. Equivalence follows FHIR R4 (read from target to source).",
           "group": [{"source": ICD10, "target": SNOMED, "element": [
               {"code": icd, "display": ICD_DISPLAY[icd],
                "target": [{"code": sct, "display": disp, "equivalence": _R4[rel], "comment": rel}]}
               for icd, (sct, disp, rel) in CONCEPT_MAP.items()]}]}
    local = {"resourceType": "ConceptMap", "id": "riverside-general-to-snomed",
             "url": f"{BASE}/ConceptMap/riverside-general-to-snomed", "version": VERSIONS["riverside-general-to-snomed"],
             "name": "RiversideGeneralToSNOMED",
             "title": "Riverside General local diagnosis codes to SNOMED CT", "status": "draft",
             "description": "Maps local hospital codes to national equivalents where one exists.",
             "group": [{"source": LOCAL_DX, "target": SNOMED, "element": [
                 {"code": c, "display": d,
                  "target": ([{"code": LOCAL_MAP[c][0], "display": LOCAL_MAP[c][1], "equivalence": LOCAL_MAP[c][2],
                               **({"comment": LOCAL_MAP[c][3]} if LOCAL_MAP[c][3] else {})}]
                             if c in LOCAL_MAP else [{"equivalence": "unmatched",
                                                      "comment": "No national concept agreed. Raised with the hospital."}])}
                 for c, d in LOCAL_CODES]}]}
    return [icd, local]
