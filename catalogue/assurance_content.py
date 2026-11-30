"""Semantic assurance content: who assessed which binding claims, by what method, with what evidence, and who
reviewed it.

The first assurance exercise covers ten priority bindings, not all of them. Every participant here is a
synthetic user exercising a role. Separating roles between synthetic users demonstrates a workflow; it does not
make any assessment independent. Genuine independent review needs an external contributor, and none has yet
taken part, so no assessment here is "independently reviewed".
"""
from __future__ import annotations

from .decision_engine import FAIL, PASS, UNKNOWN
from .model import AssuranceAssessment as A, AssuranceParticipant as P, Evidence as E, Review as RV

PARTICIPANTS = [
    P("NHC-AP-01", "Asha Mensah", "metadata steward", "Riverside INT Data Governance Group (synthetic)"),
    P("NHC-AP-02", "Owen Price", "implementation owner", "Neighbourhood application team (synthetic)"),
    P("NHC-AP-03", "Lena Varga", "semantic verifier", "Riverside INT data team (synthetic)"),
    P("NHC-AP-04", "Dr Ruth Okafor", "domain reviewer", "Riverside INT clinical lead (synthetic)"),
    P("NHC-AP-05", "Martin Hale", "assurance approver", "Riverside INT Data Governance Group (synthetic)"),
    P("NHC-AP-90", "Catalogue conformance engine", "semantic verifier", "Automated process"),
]
PEOPLE = {p.id: p for p in PARTICIPANTS}
DECLARED_BY = "NHC-AP-01"  # the steward who declares binding fidelity in the registry content

EVIDENCE = [
    E("NHC-EV-01", "schema inspection", "Patient.gender is populated in every exported Patient",
      "The binding's path exists and is populated in the neighbourhood FHIR export.", "NHC-AP-90", "2026-11-29",
      "/conformance", automated=True, result="pass"),
    E("NHC-EV-02", "value-domain validation", "Exported Patient.gender values are FHIR administrative gender codes",
      "Every value is in NHC-VD-009 (male, female, other, unknown).", "NHC-AP-90", "2026-11-29", "/conformance",
      automated=True, result="pass"),
    E("NHC-EV-03", "definition comparison", "Local sex compared with FHIR administrative gender",
      "NHC-VD-008 records sex as captured for care. FHIR Patient.gender is defined as gender for administrative purposes. "
      "The definitions differ; a receiver cannot tell which concept it holds.", "NHC-AP-03", "2026-11-29",
      "NHC-VM-01; HL7 FHIR R4 Patient.gender definition", result="observation"),
    E("NHC-EV-04", "round-trip testing", "Referral status round trip through ServiceRequest.status",
      "Pending and Accepted both become 'active'; the original cannot be recovered from the FHIR export.", "NHC-AP-90",
      "2026-11-29", "tests/test_binding_assurance.py::test_referral_status_round_trip_loses_state", automated=True,
      result="fail"),
    E("NHC-EV-05", "negative testing", "Search for a structured ReSPECT element in the published CarePlan",
      "No coded or structured ReSPECT element is present; the status is found only inside CarePlan.note text.",
      "NHC-AP-90", "2026-11-29", "catalogue/checks.py _m_respect", automated=True, result="observation"),
    E("NHC-EV-06", "round-trip testing", "Preferred place of death recovered from the published CarePlan",
      "Recoverable only by parsing narrative text; no receiver can act on it without reading.", "NHC-AP-03",
      "2026-11-29", "tests/test_binding_assurance.py::test_preferred_place_only_in_narrative", result="observation"),
    E("NHC-EV-07", "mapping verification", "ICD-10 to SNOMED CT map, version 1.0.0",
      "$translate returns the registered target for all eight ICD-10 codes; three are not equivalent (one wider, two "
      "narrower), as declared.", "NHC-AP-90", "2026-11-29",
      "tests/test_binding_assurance.py::test_icd10_map_behaves_as_registered", automated=True, result="pass"),
    E("NHC-EV-08", "mapping verification", "Riverside General local map, version 1.0.0",
      "$translate maps RGH-DX-0457 to 248279007 Frailty as equivalent, and leaves the other two codes unmatched.",
      "NHC-AP-90", "2026-11-29", "tests/test_binding_assurance.py::test_local_map_behaves_as_registered",
      automated=True, result="pass"),
    E("NHC-EV-09", "definition comparison", "Hospital definition of 'frailty syndrome' requested",
      "The hospital has not supplied its local definition, so equivalence with the SNOMED CT concept Frailty cannot be "
      "confirmed from definitions.", "NHC-AP-03", "2026-11-29", "Request to Riverside General clinical coding",
      result="observation"),
    E("NHC-EV-10", "definition comparison", "eFI category, eFI2 score and Clinical Frailty Scale compared",
      "Three distinct instruments represent one concept (frailty status). The database stores the eFI category exactly; "
      "it is superseded by eFI2 and is not interchangeable with it or with CFS.", "NHC-AP-03", "2026-11-29",
      "NHC-DE-0015, NHC-DE-0016, NHC-DE-0017", result="observation"),
    E("NHC-EV-11", "value-domain validation", "Goal achievement codes in the FHIR export",
      "First run (27 Nov): goals not started were exported as 'not-attempted', which is not in the FHIR value set. "
      "After the fix the export omits achievementStatus for planned goals and every value conforms.", "NHC-AP-90",
      "2026-11-28", "/conformance", automated=True, result="pass"),
    E("NHC-EV-12", "round-trip testing", "Hospital admission event type delivered to the application",
      "The event type is delivered unchanged and recorded in event_inbox.event_type.", "NHC-AP-90", "2026-11-29",
      "tests/test_services.py::test_end_to_end_admission", automated=True, result="pass"),
    E("NHC-EV-13", "definition comparison", "Practice identification in event subscriptions",
      "Subscriptions match on practice display name, not an ODS code; a renamed practice would stop matching silently.",
      "NHC-AP-03", "2026-11-29", "NHC-IS-03", result="observation"),
    E("NHC-EV-14", "value-domain validation", "NHS numbers pass Modulus 11", "Every stored NHS number is Modulus 11 valid.",
      "NHC-AP-90", "2026-11-29", "/conformance", automated=True, result="pass"),
]
EV = {e.id: e for e in EVIDENCE}

ASSESSMENTS = [
    A("NHC-AS-01", "NHC-BND-0018", "1", "approximate", "definition comparison", "supported",
      ["NHC-EV-01", "NHC-EV-02", "NHC-EV-03"], "NHC-AP-03", "semantic verifier", "2026-11-29",
      "Neighbourhood FHIR export, all versions to date", "Does not assess what receivers do with the value.",
      review_status="peer-reviewed", review_date="2026-11-29",
      validity_conditions=["NHC-VM-01 unchanged", "Export path unchanged"],
      finding="Technically valid, semantically different. Structural and value-domain checks pass; the definitions show "
              "the target is a different concept, so 'approximate' is the right claim."),
    A("NHC-AS-02", "NHC-BND-0018", "1", "exact", "definition comparison", "contradicted", ["NHC-EV-03"], "NHC-AP-03",
      "semantic verifier", "2026-11-29", "Neighbourhood FHIR export", "Tests the stronger claim only.",
      finding="Exact equivalence is contradicted by the definitions. Recorded alongside the declared claim without "
              "overwriting it."),
    A("NHC-AS-03", "NHC-BND-0139", "1", "lossy", "round-trip testing", "supported", ["NHC-EV-04"], "NHC-AP-90",
      "semantic verifier", "2026-11-29", "Neighbourhood FHIR export", "Only the status element was tested.",
      validity_conditions=["NHC-VM-05 unchanged"], finding="Operational state is lost: two local states become one."),
    A("NHC-AS-04", "NHC-BND-0116", "1", "text", "negative testing", "supported", ["NHC-EV-05"], "NHC-AP-90",
      "semantic verifier", "2026-11-29", "CarePlan publication to the SPR", "Does not test receivers.",
      finding="Computability is lost: ReSPECT status reaches the SPR only as narrative."),
    A("NHC-AS-05", "NHC-BND-0119", "1", "text", "round-trip testing", "supported", ["NHC-EV-06"], "NHC-AP-03",
      "semantic verifier", "2026-11-29", "CarePlan publication to the SPR", "",
      finding="Operational utility is lost: the preferred place is readable but not actionable."),
    A("NHC-AS-06", "NHC-BND-0052", "1", "approximate", "mapping verification", "supported", ["NHC-EV-07"], "NHC-AP-90",
      "semantic verifier", "2026-11-29", "ConceptMap icd10-to-snomed version 1.0.0",
      "Verifies the map behaves as registered, not that it is clinically appropriate for every use.",
      review_status="peer-reviewed", review_date="2026-11-29",
      validity_conditions=["ConceptMap/icd10-to-snomed version 1.0.0"],
      finding="Inexact by design: three of eight mappings are not equivalent, and the map says so."),
    A("NHC-AS-07", "NHC-BND-0054", "1", "mapped", "mapping verification", "supported", ["NHC-EV-08"], "NHC-AP-90",
      "semantic verifier", "2026-11-29", "ConceptMap riverside-general-to-snomed version 1.0.0",
      "Behavioural only: confirms the equivalence the map asserts, not that the assertion is right.",
      validity_conditions=["ConceptMap/riverside-general-to-snomed version 1.0.0"],
      finding="The map behaves as registered: one equivalent mapping, two explicitly unmatched."),
    A("NHC-AS-08", "NHC-BND-0054", "1", "mapped", "definition comparison", "inconclusive", ["NHC-EV-09"], "NHC-AP-03",
      "semantic verifier", "2026-11-29", "ConceptMap riverside-general-to-snomed version 1.0.0",
      "Cannot conclude without the hospital's definition.", review_status="peer-reviewed", review_date="2026-11-29",
      validity_conditions=["ConceptMap/riverside-general-to-snomed version 1.0.0"],
      finding="The equivalence claim for 'frailty syndrome' cannot be confirmed from definitions."),
    A("NHC-AS-09", "NHC-BND-0037", "1", "exact", "definition comparison", "supported", ["NHC-EV-10"], "NHC-AP-03",
      "semantic verifier", "2026-11-29", "Neighbourhood database",
      "Supports the storage claim only; the element itself is superseded.",
      finding="Stored exactly as the eFI category. A distinct concept representation from eFI2 and CFS."),
    A("NHC-AS-10", "NHC-BND-0134", "1", "mapped", "value-domain validation", "contradicted", ["NHC-EV-11"], "NHC-AP-90",
      "semantic verifier", "2026-11-27", "Neighbourhood FHIR export before the fix", "Superseded by NHC-AS-11.",
      finding="Defect found: 'not-attempted' is not a FHIR goal achievement code."),
    A("NHC-AS-11", "NHC-BND-0134", "2", "mapped", "round-trip testing", "supported", ["NHC-EV-11"], "NHC-AP-90",
      "semantic verifier", "2026-11-28", "Neighbourhood FHIR export after the fix", "Value map NHC-VM-03 only.",
      validity_conditions=["NHC-VM-03 unchanged"], finding="After the fix every exported code conforms and the map holds."),
    A("NHC-AS-12", "NHC-BND-0032", "1", "text", "definition comparison", "supported", ["NHC-EV-13"], "NHC-AP-03",
      "semantic verifier", "2026-11-29", "Event subscriptions", "",
      finding="Dependent on organisation names: matching is by display text, as declared."),
    A("NHC-AS-13", "NHC-BND-0188", "1", "exact", "round-trip testing", "supported", ["NHC-EV-12"], "NHC-AP-90",
      "semantic verifier", "2026-11-29", "Event service to neighbourhood application",
      "The event's meaning is preserved; whether it leads to the right action is assessed in NHC-DC-09.",
      finding="The admission event type survives delivery unchanged."),
    A("NHC-AS-14", "NHC-BND-0001", "1", "exact", "value-domain validation", "inconclusive", ["NHC-EV-14"], "NHC-AP-90",
      "semantic verifier", "2026-11-29", "Neighbourhood database",
      "Check-digit validity is technical evidence; it does not establish that the number identifies the right person.",
      finding="Technical conformance alone; semantic equivalence would need PDS verification."),
]
AS = {a.id: a for a in ASSESSMENTS}
PRIORITY_BINDINGS = {
    "NHC-BND-0018": "Sex to administrative gender: conceptual mismatch",
    "NHC-BND-0139": "Referral status to ServiceRequest.status: loss of operational state",
    "NHC-BND-0116": "ReSPECT status to CarePlan narrative: loss of computability",
    "NHC-BND-0119": "Preferred place of death to narrative: loss of operational utility",
    "NHC-BND-0052": "ICD-10 to SNOMED CT diagnosis: inexact semantic mapping",
    "NHC-BND-0054": "Local frailty code to SNOMED CT: equivalent mapping claim",
    "NHC-BND-0037": "eFI, eFI2 and CFS: conceptual modelling distinction",
    "NHC-BND-0134": "Goal achievement status: previously discovered conformance defect",
    "NHC-BND-0032": "Event practice identifier: dependency on organisation identification",
    "NHC-BND-0188": "Hospital admission notification: event meaning and action",
}

REVIEWS = [
    RV("NHC-RV-01", "NHC-AS-01", "NHC-AP-04", "domain reviewer", "accept",
       "Agree: the export conflates sex with administrative gender. Approximate is the honest claim.", "2026-11-29"),
    RV("NHC-RV-02", "NHC-AS-06", "NHC-AP-04", "domain reviewer", "accept",
       "Non-equivalent rows are clinically plausible as stated.", "2026-11-29"),
    RV("NHC-RV-03", "NHC-AS-08", "NHC-AP-04", "domain reviewer", "challenge",
       "Do not treat the frailty mapping as equivalent for cohort decisions until the hospital definition is seen.",
       "2026-11-29"),
]

# Formal outcomes for qualitative and evidence-based requirements, replacing descriptive notes.
QUALITATIVE = {
    ("NHC-DC-01", "R5"): {"outcome": FAIL, "assessed_on": "2026-11-29", "assessor": "NHC-AP-03", "evidence": ["NHC-EV-10"],
                          "finding": "The risk score uses NHC-DE-0015 (eFI category, superseded) rather than NHC-DE-0016 (eFI2)."},
    ("NHC-DC-04", "R3"): {"outcome": PASS, "assessed_on": "2026-11-29", "assessor": "NHC-AP-90",
                          "evidence": ["tests/test_spr.py::test_spr_refuses_without_relationship"],
                          "finding": "The SPR refuses requests without an asserted relationship and logs the asserted basis."},
    ("NHC-DC-04", "R4"): {"outcome": UNKNOWN, "assessed_on": "2026-11-29", "assessor": "NHC-AP-03", "evidence": [],
                          "finding": "Not established: the proof of concept does not trace NHS numbers against the "
                                     "Personal Demographics Service."},
    ("NHC-DC-06", "R2"): {"outcome": FAIL, "assessed_on": "2026-11-29", "assessor": "NHC-AP-03", "evidence": ["NHC-AS-03"],
                          "finding": "NHC-VM-04 maps 'Soon' approximately and NHC-VM-05 collapses two states."},
}
SEMANTIC_METHODS = {"definition comparison", "mapping verification", "round-trip testing", "negative testing",
                    "clinical or domain review", "independent review"}
