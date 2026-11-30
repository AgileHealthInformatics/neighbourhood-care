"""Registered content of the metadata catalogue.

Names follow the METeOR convention "Object class: property, representation". The
em dash METeOR uses as separator is replaced by a colon in line with house style.
"""
from __future__ import annotations

from spr.data import CONCEPT_MAP, ICD_DISPLAY, LOCAL_CODES, LOCAL_DX, SOURCES
from terminology.content import LOCAL_MAP

from .model import (Binding as B, DataElement, DataElementConcept, DecisionContext, HistoryEvent, Implementation,
                    Issue, ObjectClass, Requirement as R, ValueDomain, ValueMap, ValueMapRow)

REGISTRY_NAME = "Neighbourhood Health Metadata Catalogue"
REGISTRATION_AUTHORITY = "Riverside Neighbourhood Data Governance Group (fictional)"
LOCAL = "Riverside INT Data Governance Group"
SPRS = "SPR programme (simulated)"
NAT = "External national standard (referenced, not governed here)"
RGH = "Riverside General Hospital (simulated)"
SNOMED = "http://snomed.info/sct"
ICD10 = "http://hl7.org/fhir/sid/icd-10"
REGISTERED = "2026-11-28"

# --------------------------------------------------------------------------- implementations

IMPLEMENTATIONS = [
    Implementation("NCC-DB", "Neighbourhood Care Coordinator database", "Relational schema", "PostgreSQL",
                   "Operational store of the neighbourhood application. Paths are table.column."),
    Implementation("NCC-LOGIC", "Neighbourhood Care Coordinator derivations", "Application logic", "Python",
                   "Values computed at run time and never stored. Paths name the function."),
    Implementation("NCC-FHIR", "Neighbourhood FHIR export", "FHIR R4 Bundle (UK Core shaped)", "FHIR",
                   "Patient/$everything export from the neighbourhood application."),
    Implementation("NCC-SPR", "Care plan publication to the SPR", "FHIR R4 CarePlan", "FHIR",
                   "The CarePlan the neighbourhood application PUTs to the SPR."),
    Implementation("SPR", "Simulated SPR patient summary", "FHIR R4 Bundle", "FHIR",
                   "Patient/$summary from the simulated SPR, federating the GP record, a shared care record and central stores."),
    Implementation("SPR-ACCESS", "SPR access request context", "HTTP request headers", "HTTP",
                   "Identity, access tier and legitimate relationship asserted on every SPR request."),
    Implementation("TERM", "Terminology service", "FHIR R4 terminology resources", "FHIR",
                   "Code systems, value sets and concept maps served by the terminology service. Paths are Type/id."),
    Implementation("EVENTS", "Event notification service", "CloudEvents 1.0 envelope", "JSON",
                   "Events as published to the event notification service. Paths are envelope fields; _filtering is the "
                   "matching object removed before delivery."),
]

# --------------------------------------------------------------------------- object classes

OBJECT_CLASSES = [
    ObjectClass("NHC-OC-01", "Person", "An individual who receives, or may receive, health or care support in the neighbourhood."),
    ObjectClass("NHC-OC-02", "Condition", "A clinical condition, problem or diagnosis recorded about a person."),
    ObjectClass("NHC-OC-03", "Medication statement", "A record that a person is taking, or has been prescribed, a medicine."),
    ObjectClass("NHC-OC-04", "Allergy or intolerance", "A propensity to an adverse reaction to a substance, or a record that none is known."),
    ObjectClass("NHC-OC-05", "Laboratory test", "A pathology test result about a person."),
    ObjectClass("NHC-OC-06", "Immunisation", "The administration of a vaccine to a person."),
    ObjectClass("NHC-OC-07", "Hospital admission", "An inpatient stay in an acute hospital."),
    ObjectClass("NHC-OC-08", "Care team", "A team, from any sector, that delivers part of a person's care in the neighbourhood."),
    ObjectClass("NHC-OC-09", "Practitioner", "A member of staff of a care team."),
    ObjectClass("NHC-OC-10", "Team involvement", "The time-bounded participation of a care team in a person's care."),
    ObjectClass("NHC-OC-11", "Care plan", "A personalised care and support plan agreed with a person."),
    ObjectClass("NHC-OC-12", "Care plan goal", "An outcome within a care plan, owned by a named team."),
    ObjectClass("NHC-OC-13", "Referral", "A request from one care team to another to support a person."),
    ObjectClass("NHC-OC-14", "Task", "An action assigned to a team or practitioner in relation to a person."),
    ObjectClass("NHC-OC-15", "Contact", "An interaction between a practitioner and a person."),
    ObjectClass("NHC-OC-16", "MDT meeting", "A multidisciplinary team meeting of the neighbourhood team."),
    ObjectClass("NHC-OC-17", "MDT case review", "The discussion of one person at an MDT meeting."),
    ObjectClass("NHC-OC-18", "Access decision", "A determination of whether, and how much of, a person's record a practitioner may see."),
    ObjectClass("NHC-OC-19", "Emergency access", "A time-limited override of a restricted record."),
    ObjectClass("NHC-OC-20", "Audit event", "A record of an action taken on a record."),
    ObjectClass("NHC-OC-21", "Record item", "Any item returned by the Single Patient Record, regardless of type."),
    ObjectClass("NHC-OC-22", "Patient contribution", "Content a person adds to their own record."),
    ObjectClass("NHC-OC-23", "Neighbourhood", "A defined population and geography served by an integrated neighbourhood team."),
    ObjectClass("NHC-OC-25", "Condition reconciliation", "The process of deciding whether a diagnosis recorded elsewhere should enter the neighbourhood record."),
    ObjectClass("NHC-OC-26", "Derived value", "A value computed from source data by a service, such as a mapping or classification."),
    ObjectClass("NHC-OC-24", "Event notification", "A lightweight notice that something has happened to a person, sent by a source system through the event notification service."),
]
_OC = {o.name: o.id for o in OBJECT_CLASSES}

# --------------------------------------------------------------------------- value domains

def _vd(id, name, datatype, representation, definition, permissible=None, **kw):
    perm = [(p, p) if isinstance(p, str) else p for p in (permissible or [])]
    return ValueDomain(id, name, datatype, representation, definition, perm, **kw)


VALUE_DOMAINS = [
    _vd("NHC-VD-001", "NHS number", "String", "N(10), Modulus 11 check digit",
        "The ten-digit NHS number. Synthetic numbers use the 999 range, which is never issued.",
        check="nhs", layer="National core", steward=NAT, status="Standard",
        reference="NHS Data Model and Dictionary: NHS NUMBER"),
    _vd("NHC-VD-002", "Personal name", "String", "A(1..80)", "A name component as the person uses it."),
    _vd("NHC-VD-003", "Calendar date", "Date", "ISO 8601 YYYY-MM-DD", "A calendar date.", check="date",
        layer="National core", steward=NAT, status="Standard"),
    _vd("NHC-VD-004", "Date and time", "DateTime", "ISO 8601 YYYY-MM-DDThh:mm:ss", "A date and time of day.",
        check="datetime", layer="National core", steward=NAT, status="Standard"),
    _vd("NHC-VD-005", "Narrative text", "String", "Free text, unbounded", "Unstructured narrative."),
    _vd("NHC-VD-006", "Short text", "String", "Free text, up to 300 characters", "A short label or statement."),
    _vd("NHC-VD-007", "Indicator", "Boolean", "true | false", "Whether a condition holds.",
        [("true", "Yes"), ("false", "No")], check="bool"),
    _vd("NHC-VD-008", "Sex, local code", "String", "Code", "The person's sex as recorded locally.",
        ["Female", "Male", "Unknown"], status="Recorded"),
    _vd("NHC-VD-009", "Administrative gender, FHIR", "Code", "http://hl7.org/fhir/administrative-gender",
        "Gender for administrative purposes, as defined by HL7 FHIR.",
        [("female", "Female"), ("male", "Male"), ("other", "Other"), ("unknown", "Unknown")],
        code_system="http://hl7.org/fhir/administrative-gender", layer="National core", steward=NAT, status="Standard"),
    _vd("NHC-VD-010", "UK postcode", "String", "Postcode format, for example RV2 1YP", "A UK postcode.",
        check="postcode", layer="National core", steward=NAT, status="Standard"),
    _vd("NHC-VD-011", "Telephone number", "String", "Digits and spaces", "A telephone number."),
    _vd("NHC-VD-012", "Living situation, local code", "String", "Code", "Who the person lives with, or where.",
        ["Lives alone", "Lives with partner", "Lives with family", "Supported housing", "Care home"]),
    _vd("NHC-VD-013", "Electronic Frailty Index category", "String", "Code", "The category from the original eFI.",
        ["Fit", "Mild", "Moderate", "Severe"], layer="National core", steward=NAT, status="Superseded",
        reference="Electronic Frailty Index (eFI), superseded by eFI2"),
    _vd("NHC-VD-014", "Electronic Frailty Index 2 score", "Decimal", "0.000 to 1.000",
        "The eFI2 score. Categorisation thresholds must be confirmed against the published eFI2 specification "
        "before this domain is implemented.", check="decimal", layer="National core", steward=NAT, status="Standard",
        reference="Electronic Frailty Index 2 (eFI2)"),
    _vd("NHC-VD-015", "Clinical Frailty Scale score", "Integer", "1 to 9", "The Clinical Frailty Scale level.",
        [("1", "Very fit"), ("2", "Fit"), ("3", "Managing well"), ("4", "Living with very mild frailty"),
         ("5", "Living with mild frailty"), ("6", "Living with moderate frailty"), ("7", "Living with severe frailty"),
         ("8", "Living with very severe frailty"), ("9", "Terminally ill")],
        layer="National core", steward=NAT, status="Standard", reference="Clinical Frailty Scale, version 2.0"),
    _vd("NHC-VD-016", "Count", "Integer", "0 or more", "A count of occurrences.", check="int"),
    _vd("NHC-VD-017", "SNOMED CT concept identifier", "Code", "SCTID, 6 to 18 digits, Verhoeff check digit",
        "A concept identifier from SNOMED CT (UK edition).", code_system=SNOMED, check="sctid",
        layer="National core", steward=NAT, status="Standard", reference="SNOMED CT UK edition"),
    _vd("NHC-VD-018", "ICD-10 code", "Code", "Letter, two digits, optional decimal extension",
        "A code from the International Classification of Diseases, 10th revision.", code_system=ICD10, check="icd10",
        layer="National core", steward=NAT, status="Standard", reference="ICD-10 (WHO), UK use"),
    _vd("NHC-VD-019", "Riverside General local diagnosis code", "Code", "RGH-DX-nnnn",
        "A diagnosis code local to Riverside General Hospital, with no national equivalent.",
        LOCAL_CODES, code_system=LOCAL_DX, layer="Regional (ICS)", steward=RGH, status="Recorded"),
    _vd("NHC-VD-020", "LOINC code", "Code", "nnnnn-n, Mod 10 check digit", "A laboratory test code from LOINC.",
        code_system="http://loinc.org", check="loinc", layer="National core", steward=NAT, status="Standard",
        reference="LOINC"),
    _vd("NHC-VD-021", "Condition group, local code", "String", "Code",
        "A grouping of long-term conditions aligned to the framework's priority conditions.",
        ["CVD", "Diabetes", "COPD", "Dementia", "Mental health", "Other"],
        reference="Neighbourhood Health Framework, Goal 1 (priority conditions)"),
    _vd("NHC-VD-022", "Priority cohort, local code", "String", "Code",
        "A high-priority cohort, operationalised locally from the Neighbourhood Health Framework.",
        ["Frailty", "End of life", "Care home", "Housebound", "Multiple LTCs"],
        reference="Neighbourhood Health Framework, Goal 1 (high-priority cohorts)"),
    _vd("NHC-VD-023", "Risk tier, local code", "String", "Code", "A tier from the neighbourhood risk score.",
        ["Very high", "High", "Moderate", "Low"]),
    _vd("NHC-VD-024", "Care team type, local code", "String", "Code", "The kind of service a care team provides.",
        ["GP practice", "Care co-ordination hub", "Community nursing", "Frailty and therapies", "Community mental health",
         "Adult social care", "Specialist palliative care", "Social prescribing", "Community pharmacy"]),
    _vd("NHC-VD-025", "Organisational sector, local code", "String", "Code", "The sector a care team belongs to.",
        ["General practice", "NHS community", "NHS mental health", "Local authority", "VCSE", "Community pharmacy"]),
    _vd("NHC-VD-026", "Team involvement role, local code", "String", "Code", "The part a team plays in a person's care.",
        ["Registered GP", "Lead", "Contributing"]),
    _vd("NHC-VD-027", "Team involvement status, local code", "String", "Code", "Whether a team is still involved.",
        ["Active", "Discharged"]),
    _vd("NHC-VD-028", "Care plan status, local code", "String", "Code", "Whether a plan has been agreed with the person.",
        ["Draft", "Agreed"]),
    _vd("NHC-VD-029", "Request status, FHIR", "Code", "http://hl7.org/fhir/request-status", "FHIR request status.",
        ["draft", "active", "on-hold", "revoked", "completed", "entered-in-error", "unknown"],
        code_system="http://hl7.org/fhir/request-status", layer="National core", steward=NAT, status="Standard"),
    _vd("NHC-VD-030", "Goal status, local code", "String", "Code", "Progress against a care plan goal.",
        ["Not started", "In progress", "Achieved"]),
    _vd("NHC-VD-031", "Goal achievement status, FHIR", "Code", "http://terminology.hl7.org/CodeSystem/goal-achievement",
        "FHIR goal achievement status.",
        ["in-progress", "improving", "worsening", "no-change", "achieved", "sustaining", "not-achieved", "no-progress",
         "not-attainable"], code_system="http://terminology.hl7.org/CodeSystem/goal-achievement",
        layer="National core", steward=NAT, status="Standard"),
    _vd("NHC-VD-032", "Preferred place of death, local code", "String", "Code", "Where the person would prefer to die.",
        ["Home", "Hospice", "Care home", "Hospital"]),
    _vd("NHC-VD-033", "Referral urgency, local code", "String", "Code", "How quickly the referrer needs a response.",
        ["Routine", "Soon", "Urgent"]),
    _vd("NHC-VD-034", "Request priority, FHIR", "Code", "http://hl7.org/fhir/request-priority", "FHIR request priority.",
        ["routine", "urgent", "asap", "stat"], code_system="http://hl7.org/fhir/request-priority",
        layer="National core", steward=NAT, status="Standard"),
    _vd("NHC-VD-035", "Referral status, local code", "String", "Code", "Where a referral is in its life cycle.",
        ["Pending", "Accepted", "Declined", "Completed"]),
    _vd("NHC-VD-036", "Task status, local code", "String", "Code", "Whether a task is outstanding.", ["Open", "Done"]),
    _vd("NHC-VD-037", "Task status, FHIR", "Code", "http://hl7.org/fhir/task-status", "FHIR task status.",
        ["draft", "requested", "received", "accepted", "rejected", "ready", "cancelled", "in-progress", "on-hold",
         "failed", "completed", "entered-in-error"], code_system="http://hl7.org/fhir/task-status",
        layer="National core", steward=NAT, status="Standard"),
    _vd("NHC-VD-038", "Task origin, local code", "String", "Code", "What gave rise to a task.", ["Manual", "MDT", "Referral", "Event"]),
    _vd("NHC-VD-039", "Contact type, local code", "String", "Code", "The mode of a contact.",
        ["Home visit", "Telephone", "Clinic", "Video", "Care home visit"]),
    _vd("NHC-VD-040", "Legitimate relationship basis, local code", "String", "Code",
        "The relationship that justifies access to a person's record for direct care.",
        ["Registered GP practice", "Active member of the care team", "Pending referral to your team",
         "Consent to share across the neighbourhood team", "Break-glass access"]),
    _vd("NHC-VD-041", "SPR access tier", "String", "Code", "The tier that decides which record items a role may see.",
        ["clinical", "care", "support"], layer="National core", steward=SPRS),
    _vd("NHC-VD-042", "SPR data quality flag", "Code", "https://spr.example/CodeSystem/data-quality",
        "A flag the SPR attaches when federating differently coded sources.",
        [("possible-duplicate", "Probably the same condition as one already in the GP record"),
         ("mapped-from-icd10", "Translated from ICD-10 to SNOMED CT"),
         ("unmapped-code", "ICD-10 code with no SNOMED CT mapping"),
         ("unmapped-local-code", "Local code with no national meaning"),
         ("mapped-from-local-code", "Local code translated to SNOMED CT by the terminology service"),
         ("terminology-unavailable", "A required terminology operation could not be performed"),
         ("translation-not-assessed", "No determination of mapping availability has been made"),
         ("duplicate-status-unknown", "Duplicate assessment could not be completed"),
         ("validation-not-assessed", "Code validity could not be established"),
         ("cached-translation", "Translation relies on previously obtained evidence"),
         ("terminology-version-mismatch", "Available evidence relates to an incompatible version"),
         ("semantic-review-required", "Automated interpretation is insufficient for the proposed use"),
         ("not-in-gp-record", "Recorded in hospital, not yet in the GP record")],
        code_system="https://spr.example/CodeSystem/data-quality", layer="National core", steward=SPRS),
    _vd("NHC-VD-043", "SPR record source", "URI", "https://spr.example/source/...",
        "The source system that supplied a record item.", list(SOURCES.items()), layer="National core", steward=SPRS),
    _vd("NHC-VD-044", "Quantity with free-text unit", "Quantity", "Decimal value with unit as text",
        "A measured value. Units are carried as text, not as UCUM codes.", check="decimal", status="Recorded"),
    _vd("NHC-VD-045", "Medicine, free text", "String", "Free text", "A medicine name and strength, not coded in dm+d.",
        status="Recorded"),
    _vd("NHC-VD-046", "Version number", "Integer", "1 or more", "A version assigned by the system of record.", check="int"),
    _vd("NHC-VD-047", "MDT case status, local code", "String", "Code", "Whether a listed case has been discussed.",
        ["Listed", "Discussed"]),
    _vd("NHC-VD-048", "Practitioner role, free text", "String", "Free text", "A job title as entered locally.",
        status="Recorded"),
    _vd("NHC-VD-049", "Local reference", "Integer", "Internal identifier", "A reference to another item in the same system.",
        check="int"),
    _vd("NHC-VD-050", "MDT meeting status, local code", "String", "Code", "Whether a meeting has taken place.",
        ["Planned", "Held"]),
    _vd("NHC-VD-051", "Neighbourhood code, local", "String", "A(3)N(2)", "A short code for a neighbourhood."),
    _vd("NHC-VD-052", "Event type", "String", "Code", "The kind of event published to the event notification service.",
        [("hospital-admission", "Admitted to hospital"), ("hospital-discharge", "Discharged from hospital"),
         ("care-plan-patient-contribution", "The person added to their care plan")], layer="National core", steward=SPRS),
    _vd("NHC-VD-053", "Event processing status, local code", "String", "Code", "What the neighbourhood application did with an event.",
        [("Received", "Received, no action yet"), ("Assigned", "A task has been assigned to the lead professional's team"),
         ("Acknowledged", "The task has been acknowledged"), ("Completed", "The task has been completed with an outcome"),
         ("Escalated", "Not acknowledged within the agreed time"), ("Not on caseload", "No neighbourhood record"),
         ("Ignored", "Event type not handled")]),
    _vd("NHC-VD-056", "Terminology release", "String", "YYYY.N", "The release of terminology content a derived value was "
        "produced under.", steward="Terminology service (simulated)"),
    _vd("NHC-VD-057", "Reconciliation status, local code", "String", "Code", "Where a hospital diagnosis is in reconciliation.",
        [("Pending reconciliation", "Evidence needed to interpret it is not established"), ("Ready for review", "Assessable now"),
         ("Adopted", "Added to the neighbourhood record"), ("Not adoptable", "A mandatory requirement fails"),
         ("Reassessment required", "A terminology change affects an adopted diagnosis"), ("Dismissed", "Not to be adopted")]),
    _vd("NHC-VD-058", "Decision operability status", "String", "Code", "The non-compensatory decision status.",
        [("Supported", ""), ("Conditionally supported", ""), ("Unsupported", ""), ("Not assured", ""), ("Not applicable", "")]),
    _vd("NHC-VD-059", "Duplicate assessment outcome", "String", "Code", "Outcome of a duplicate assessment for one diagnosis.",
        [("none-found", "Completed: no duplicate"), ("possible-duplicate", "Possible duplicate"),
         ("unknown", "Could not be completed"), ("not assessed", "Not assessed"), ("not-assessable", "No national code"),
         ("not-required", "Not required (GP-recorded)")]),
    _vd("NHC-VD-060", "Mapping equivalence, FHIR R4", "Code", "Code", "ConceptMap equivalence, or native for a code already "
        "in the target system.", [("native", ""), ("equivalent", ""), ("wider", ""), ("narrower", ""), ("inexact", ""),
                                  ("unmatched", "")], layer="National core", steward=NAT),
    _vd("NHC-VD-054", "Event identifier", "String", "UUID", "A globally unique identifier for one event, used to discard duplicates.",
        layer="National core", steward=SPRS),
    _vd("NHC-VD-055", "Resource locator", "URI", "Absolute URL", "Where the detail behind an event can be retrieved.",
        layer="National core", steward=SPRS),
]

# --------------------------------------------------------------------------- data elements

_DEC_DEF = {
    "Person: frailty status": "The degree of frailty a person is living with.",
    "Person: sex or gender": "The person's sex or gender as recorded for care or administration. "
                             "Sex and administrative gender are distinct concepts; both are registered under this concept "
                             "so that the difference is visible.",
    "Condition: diagnosis": "What the condition is, identified by a code.",
    "Care plan: status": "Whether the plan is in force.",
    "Person: high-priority status": "Whether, and how strongly, a person should be prioritised for proactive neighbourhood care.",
}

DATA_ELEMENTS: list[DataElement] = []


def de(id, name, concept, vd, definition, *, layer="Neighbourhood extension", status="Qualified", steward=LOCAL,
       bindings=(), **kw):
    oc, _, prop = concept.partition(": ")
    history = kw.pop("history", None) or [HistoryEvent(REGISTERED, "Candidate", "Submitted for registration."),
                                           HistoryEvent(REGISTERED, status, "Registration status assigned.")]
    DATA_ELEMENTS.append(DataElement(id, name, concept, vd, definition, layer, status, steward,
                                     bindings=list(bindings), history=history, **kw))


# Person ----------------------------------------------------------------------
de("NHC-DE-0001", "Person: identifier, NHS number", "Person: identifier", "NHC-VD-001",
   "The NHS number that uniquely identifies the person across health and care.", layer="National core",
   status="Standard", steward=NAT, reference="NHS Data Model and Dictionary: NHS NUMBER; HL7 UK Core Patient.identifier",
   guide="Use as the primary key for matching across systems. Verify against the Personal Demographics Service in live use.",
   bindings=[B("NCC-DB", "patient.nhs_number", obligation="Mandatory", fidelity="exact", id="NHC-BND-0001"),
             B("NCC-FHIR", "Patient.identifier[system=https://fhir.nhs.uk/Id/nhs-number].value", obligation="Mandatory", fidelity="exact", id="NHC-BND-0002"),
             B("SPR", "Patient.identifier[system=https://fhir.nhs.uk/Id/nhs-number].value", obligation="Mandatory", fidelity="exact", id="NHC-BND-0003"),
             B("NCC-SPR", "CarePlan.subject.identifier.value", obligation="Mandatory", fidelity="exact", id="NHC-BND-0004"),
             B("EVENTS", "data.nhs_number", obligation="Mandatory", fidelity="exact", id="NHC-BND-0005"),
             B("NCC-DB", "event_inbox.nhs_number", obligation="Mandatory", fidelity="exact", id="NHC-BND-0006"),
             B("SPR-ACCESS", "identifier query parameter", obligation="Mandatory", vd="", fidelity="exact", id="NHC-BND-0007")])
de("NHC-DE-0002", "Person: given name, text", "Person: given name", "NHC-VD-002", "The person's first name.",
   layer="National core", bindings=[B("NCC-DB", "patient.given_name", obligation="Mandatory", id="NHC-BND-0008"),
                                    B("NCC-FHIR", "Patient.name.given", id="NHC-BND-0009"), B("SPR", "Patient.name.given", id="NHC-BND-0010")])
de("NHC-DE-0003", "Person: family name, text", "Person: family name", "NHC-VD-002", "The person's surname.",
   layer="National core", bindings=[B("NCC-DB", "patient.family_name", obligation="Mandatory", id="NHC-BND-0011"),
                                    B("NCC-FHIR", "Patient.name.family", id="NHC-BND-0012"), B("SPR", "Patient.name.family", id="NHC-BND-0013")])
de("NHC-DE-0004", "Person: date of birth, date", "Person: date of birth", "NHC-VD-003", "The date the person was born.",
   layer="National core", status="Standard", steward=NAT, reference="NHS Data Model and Dictionary: PERSON BIRTH DATE",
   bindings=[B("NCC-DB", "patient.date_of_birth", obligation="Mandatory", fidelity="exact", id="NHC-BND-0014"), B("NCC-FHIR", "Patient.birthDate", fidelity="exact", id="NHC-BND-0015"),
             B("SPR", "Patient.birthDate", fidelity="exact", id="NHC-BND-0016")])
de("NHC-DE-0005", "Person: sex, local code", "Person: sex or gender", "NHC-VD-008",
   "The person's sex as captured by the neighbourhood application.", status="Recorded",
   guide="Recorded but not qualified: the application's export places this value in FHIR Patient.gender, which "
         "means administrative gender. See NHC-VM-01.",
   bindings=[B("NCC-DB", "patient.sex", id="NHC-BND-0017"),
             B("NCC-FHIR", "Patient.gender", fidelity="approximate", vd="NHC-VD-009", value_map="NHC-VM-01",
               note="Local sex is exported as FHIR administrative gender, a different concept.", id="NHC-BND-0018")])
de("NHC-DE-0006", "Person: administrative gender, FHIR code", "Person: sex or gender", "NHC-VD-009",
   "Gender for administrative purposes, as used in FHIR Patient.gender.", layer="National core", status="Standard",
   steward=NAT, bindings=[B("SPR", "Patient.gender", id="NHC-BND-0019")])
de("NHC-DE-0007", "Person: usual address, text", "Person: usual address", "NHC-VD-005",
   "The person's usual address as a single line of text.", layer="National core",
   bindings=[B("NCC-DB", "patient.address", id="NHC-BND-0020"), B("NCC-FHIR", "Patient.address.text", id="NHC-BND-0021"), B("SPR", "Patient.address.text", id="NHC-BND-0022")])
de("NHC-DE-0008", "Person: postcode of usual address, code", "Person: postcode of usual address", "NHC-VD-010",
   "The postcode of the person's usual address.", layer="National core", status="Standard", steward=NAT,
   reference="NHS Data Model and Dictionary: POSTCODE OF USUAL ADDRESS",
   bindings=[B("NCC-DB", "patient.postcode", id="NHC-BND-0023"), B("NCC-FHIR", "Patient.address.postalCode", id="NHC-BND-0024"),
             B("SPR", "Patient.address.postalCode", id="NHC-BND-0025")])
de("NHC-DE-0009", "Person: telephone number, text", "Person: telephone number", "NHC-VD-011",
   "A number on which the person can be contacted.", layer="National core",
   bindings=[B("NCC-DB", "patient.phone", id="NHC-BND-0026"), B("NCC-FHIR", "Patient.telecom.value", id="NHC-BND-0027"), B("SPR", "Patient.telecom.value", id="NHC-BND-0028")])
de("NHC-DE-0010", "Person: registered GP practice, name", "Person: registered GP practice", "NHC-VD-006",
   "The general practice with which the person is registered.", layer="National core", status="Recorded",
   guide="Carried as a display name only. A live implementation should use the ODS organisation code.",
   bindings=[B("NCC-DB", "patient.registered_practice_id", vd="", note="Reference to care_team.", id="NHC-BND-0029"),
             B("NCC-FHIR", "Patient.generalPractitioner.display", fidelity="text", id="NHC-BND-0030"),
             B("SPR", "Patient.generalPractitioner.display", fidelity="text", id="NHC-BND-0031"),
             B("EVENTS", "_filtering.registered_practice", fidelity="text",
               note="Used only to match subscriptions, then removed before delivery. Matching on a name, not an ODS code.", id="NHC-BND-0032")])
de("NHC-DE-0011", "Person: living situation, local code", "Person: living situation", "NHC-VD-012",
   "Who the person lives with, or whether they live in a care home or supported housing.",
   bindings=[B("NCC-DB", "patient.living_situation", id="NHC-BND-0033")])
de("NHC-DE-0012", "Person: housebound indicator", "Person: housebound status", "NHC-VD-007",
   "Whether the person is unable to leave home without significant help.",
   reference="Neighbourhood Health Framework, Goal 1 (housebound cohort)", bindings=[B("NCC-DB", "patient.housebound", id="NHC-BND-0034")])
de("NHC-DE-0013", "Person: care home resident indicator", "Person: care home residence", "NHC-VD-007",
   "Whether the person lives in a care home.", reference="Neighbourhood Health Framework, Goal 1 (care home residents)",
   bindings=[B("NCC-DB", "patient.care_home", id="NHC-BND-0035")])
de("NHC-DE-0014", "Person: approaching end of life indicator", "Person: end of life status", "NHC-VD-007",
   "Whether the person has been identified as likely to be in the last year of life.",
   reference="Neighbourhood Health Framework, Goal 1 (end of life cohort)", bindings=[B("NCC-DB", "patient.end_of_life", id="NHC-BND-0036")])
de("NHC-DE-0015", "Person: frailty, eFI category", "Person: frailty status", "NHC-VD-013",
   "The person's category on the original electronic Frailty Index.", layer="National core", status="Superseded",
   steward=NAT, superseded_by="NHC-DE-0016",
   guide="Superseded by NHC-DE-0016 (eFI2). Still bound in the neighbourhood application and its risk score.",
   history=[HistoryEvent(REGISTERED, "Standard", "Registered as the national frailty identification measure."),
            HistoryEvent(REGISTERED, "Superseded", "Superseded by NHC-DE-0016 following the national move to eFI2.")],
   bindings=[B("NCC-DB", "patient.efi_category", obligation="Mandatory", fidelity="exact", id="NHC-BND-0037")])
de("NHC-DE-0016", "Person: frailty, eFI2 score", "Person: frailty status", "NHC-VD-014",
   "The person's score on the Electronic Frailty Index 2.", layer="National core", status="Standard", steward=NAT,
   supersedes="NHC-DE-0015", reference="SNOMED CT UK edition 1423641000000104 | Electronic Frailty Index 2 score",
   guide="Registered but not yet implemented by any system in the neighbourhood. The observable concept is available in the terminology service.")
de("NHC-DE-0017", "Person: frailty, Clinical Frailty Scale score", "Person: frailty status", "NHC-VD-015",
   "The person's level on the Clinical Frailty Scale, assessed by a clinician.", layer="National core",
   status="Standard", steward=NAT, bindings=[B("NCC-DB", "patient.cfs_score", fidelity="exact", id="NHC-BND-0038")])
de("NHC-DE-0018", "Person: non-elective admissions in previous 12 months, count", "Person: non-elective admissions",
   "NHC-VD-016", "The number of emergency hospital admissions in the 12 months before today.",
   derived_from=["NHC-DE-0048"],
   guide="Recorded locally in the neighbourhood application. Should be derived from SPR hospital admissions "
         "(NHC-DE-0048) so that the two cannot drift apart.",
   bindings=[B("NCC-DB", "patient.nel_admissions_12m", id="NHC-BND-0039")])
de("NHC-DE-0019", "Person: consent to share across the neighbourhood team indicator", "Person: sharing consent",
   "NHC-VD-007", "Whether the person agrees that every team in the neighbourhood may see their record for direct care.",
   bindings=[B("NCC-DB", "patient.consent_to_share", obligation="Mandatory", id="NHC-BND-0040")])
de("NHC-DE-0020", "Person: lead professional, practitioner reference", "Person: lead professional", "NHC-VD-049",
   "The named practitioner who co-ordinates the person's care across all teams.",
   bindings=[B("NCC-DB", "patient.lead_practitioner_id", id="NHC-BND-0041"),
             B("NCC-FHIR", "CareTeam.participant.member.display", fidelity="text",
               note="Exported as a CareTeam participant with role text 'Lead professional'.", id="NHC-BND-0042")])
de("NHC-DE-0021", "Person: high-priority cohort, local code", "Person: high-priority status", "NHC-VD-022",
   "The framework high-priority cohorts the person belongs to. A person may belong to several.",
   derived_from=["NHC-DE-0015", "NHC-DE-0014", "NHC-DE-0013", "NHC-DE-0012", "NHC-DE-0030"],
   derivation="Frailty if eFI is Moderate or Severe; End of life, Care home, Housebound from the indicators; "
              "Multiple LTCs if two or more conditions are recorded.",
   bindings=[B("NCC-LOGIC", "app.services.cohorts", obligation="Derived", id="NHC-BND-0043")])
de("NHC-DE-0022", "Person: risk tier, local code", "Person: high-priority status", "NHC-VD-023",
   "The person's tier on the neighbourhood's illustrative additive risk score.",
   derived_from=["NHC-DE-0015", "NHC-DE-0030", "NHC-DE-0014", "NHC-DE-0013", "NHC-DE-0012", "NHC-DE-0018", "NHC-DE-0011"],
   derivation="eFI Mild +1, Moderate +2, Severe +3; +1 per priority condition group up to 3; end of life +3; "
              "care home +2 or housebound +1; +1 per admission up to 3; lives alone +1. "
              "Very high 8 or more, High 5 to 7, Moderate 2 to 4, Low under 2.",
   guide="A local variant of the national concept of high-priority status. Uncalibrated: not for clinical use.",
   bindings=[B("NCC-LOGIC", "app.services.risk", obligation="Derived", id="NHC-BND-0044")])
de("NHC-DE-0023", "Person: complex needs indicator", "Person: high-priority status", "NHC-VD-007",
   "Whether the person counts as having complex needs for the 95% agreed care plan ambition.",
   derived_from=["NHC-DE-0022", "NHC-DE-0021"],
   derivation="True if the risk tier is High or Very high, or the person is in the Frailty, End of life, Care home "
              "or Housebound cohort.", reference="10 Year Health Plan: 95% of people with complex needs to have an agreed care plan by 2027",
   bindings=[B("NCC-LOGIC", "app.services.is_complex", obligation="Derived", id="NHC-BND-0045")])

# Condition --------------------------------------------------------------------
de("NHC-DE-0030", "Condition: diagnosis, SNOMED CT code", "Condition: diagnosis", "NHC-VD-017",
   "The condition, identified by a SNOMED CT concept.", layer="National core", status="Standard", steward=NAT,
   bindings=[B("NCC-DB", "condition.snomed_code", obligation="Mandatory", fidelity="exact", id="NHC-BND-0046"),
             B("NCC-FHIR", "Condition.code.coding[system=http://snomed.info/sct].code", fidelity="exact", id="NHC-BND-0047"),
             B("SPR", "Condition.code.coding[system=http://snomed.info/sct].code", fidelity="exact",
               note="Native SNOMED CT codes only. Codes the SPR derives by translation are no longer added to the "
                    "original CodeableConcept; they are recorded separately with provenance (NHC-BND-0199).", id="NHC-BND-0048"),
             B("SPR", "Condition.extension[url=https://spr.example/StructureDefinition/semantic-mapping].extension[url=target].valueCoding.code",
               fidelity="mapped", note="Mapping target with its concept map, version, equivalence, evidence and time. "
               "Demonstrator extension, not a national one. Non-equivalent mappings are flagged semantic-review-required.",
               rationale="Equivalence is carried per mapping, so a receiver can tell an exact translation from an approximate one.",
               id="NHC-BND-0199"),
             B("TERM", "CodeSystem/snomed-subset", note="The code system every SNOMED CT value is validated against.", vd="", id="NHC-BND-0049")])
de("NHC-DE-0031", "Condition: diagnosis, ICD-10 code", "Condition: diagnosis", "NHC-VD-018",
   "The condition, identified by an ICD-10 code.", layer="National core", status="Standard", steward=NAT,
   guide="Arrives from hospital sources. Translated to SNOMED CT with NHC-VM-07, where equivalence is often inexact.",
   bindings=[B("SPR", "Condition.code.coding[system=http://hl7.org/fhir/sid/icd-10].code", fidelity="exact", id="NHC-BND-0050"),
             B("TERM", "CodeSystem/icd10-subset", vd="", id="NHC-BND-0051"),
             B("TERM", "ConceptMap/icd10-to-snomed", value_map="NHC-VM-07", vd="",
               note="Translation to SNOMED CT applied by the SPR at query time.", fidelity="approximate", id="NHC-BND-0052")])
de("NHC-DE-0032", "Condition: diagnosis, Riverside General local code", "Condition: diagnosis", "NHC-VD-019",
   "The condition, identified by a code local to Riverside General Hospital.", layer="Regional (ICS)",
   status="Recorded", steward=RGH,
   guide="Recorded so that its use is visible. It has no national meaning and should be replaced at source.",
   bindings=[B("SPR", f"Condition.code.coding[system={LOCAL_DX}].code", fidelity="exact", id="NHC-BND-0053"),
             B("TERM", "ConceptMap/riverside-general-to-snomed", value_map="NHC-VM-08", vd="",
               note="One of three local codes has a national equivalent.", fidelity="mapped", id="NHC-BND-0054")])
de("NHC-DE-0033", "Condition: diagnosis, display text", "Condition: diagnosis", "NHC-VD-006",
   "A human-readable name for the condition.", layer="National core",
   bindings=[B("NCC-DB", "condition.display", id="NHC-BND-0055"), B("NCC-FHIR", "Condition.code.text", id="NHC-BND-0056"), B("SPR", "Condition.code.text", id="NHC-BND-0057")])
de("NHC-DE-0034", "Condition: condition group, local code", "Condition: condition group", "NHC-VD-021",
   "The priority condition group the condition belongs to.", derived_from=["NHC-DE-0030"],
   derivation="Value set membership in the terminology service, first match wins: dementia, CVD, diabetes, COPD, "
              "mental health (excluding dementia). The synthetic seed still uses an equivalent local table.",
   bindings=[B("NCC-DB", "condition.category", id="NHC-BND-0058"),
             B("TERM", "ValueSet/priority-long-term-conditions", obligation="Derived", vd="",
               note="Union of the five intensional condition group value sets.", id="NHC-BND-0059")])
de("NHC-DE-0035", "Condition: onset date", "Condition: onset", "NHC-VD-003",
   "The date the condition began, as far as known.", layer="National core",
   bindings=[B("NCC-DB", "condition.onset_date", id="NHC-BND-0060"), B("NCC-FHIR", "Condition.onsetDateTime", id="NHC-BND-0061")])
de("NHC-DE-0036", "Condition: recorded date", "Condition: recording", "NHC-VD-003",
   "The date the condition was first recorded in the source system.", layer="National core",
   guide="Not the same as onset. Receivers must not treat one as the other.",
   bindings=[B("SPR", "Condition.recordedDate", id="NHC-BND-0062")])

# Medicines, allergies, results, immunisations, admissions (SPR) ----------------
de("NHC-DE-0040", "Medication statement: medicine, text", "Medication statement: medicine", "NHC-VD-045",
   "The medicine and strength the person is taking.", layer="National core", status="Recorded", steward=SPRS,
   guide="Not coded in dm+d, so it cannot drive decision support or reconciliation.",
   bindings=[B("SPR", "MedicationStatement.medicationCodeableConcept.text", fidelity="text", id="NHC-BND-0063")])
de("NHC-DE-0041", "Medication statement: dosage instruction, text", "Medication statement: dosage", "NHC-VD-005",
   "How the medicine is to be taken.", layer="National core", steward=SPRS,
   bindings=[B("SPR", "MedicationStatement.dosage.text", id="NHC-BND-0064")])
de("NHC-DE-0042", "Allergy or intolerance: substance or finding, SNOMED CT code", "Allergy or intolerance: substance",
   "NHC-VD-017", "The substance, or a finding that no allergy is known.", layer="National core", status="Standard",
   steward=NAT, bindings=[B("SPR", "AllergyIntolerance.code.coding.code", id="NHC-BND-0065")])
de("NHC-DE-0043", "Laboratory test: test, LOINC code", "Laboratory test: test", "NHC-VD-020",
   "The test performed.", layer="National core", status="Standard", steward=NAT,
   bindings=[B("SPR", "Observation.code.coding.code", id="NHC-BND-0066"), B("TERM", "CodeSystem/loinc-subset", vd="", id="NHC-BND-0067")])
de("NHC-DE-0044", "Laboratory test: result, quantity", "Laboratory test: result", "NHC-VD-044",
   "The numeric result and its unit.", layer="National core", status="Recorded", steward=SPRS,
   guide="Units are free text. UCUM coding is needed before results can be compared across laboratories.",
   bindings=[B("SPR", "Observation.valueQuantity.value", id="NHC-BND-0068")])
de("NHC-DE-0045", "Laboratory test: specimen date and time", "Laboratory test: timing", "NHC-VD-004",
   "When the specimen was taken.", layer="National core", steward=SPRS,
   bindings=[B("SPR", "Observation.effectiveDateTime", id="NHC-BND-0069")])
de("NHC-DE-0046", "Immunisation: vaccine, text", "Immunisation: vaccine", "NHC-VD-005",
   "The vaccine given.", layer="National core", status="Recorded", steward=SPRS,
   bindings=[B("SPR", "Immunization.vaccineCode.text", fidelity="text", id="NHC-BND-0070")])
de("NHC-DE-0047", "Immunisation: date given", "Immunisation: timing", "NHC-VD-003",
   "The date the vaccine was given.", layer="National core", steward=SPRS,
   bindings=[B("SPR", "Immunization.occurrenceDateTime", id="NHC-BND-0071")])
de("NHC-DE-0048", "Hospital admission: admission date", "Hospital admission: start", "NHC-VD-003",
   "The date the person was admitted.", layer="National core", steward=SPRS, bindings=[B("SPR", "Encounter.period.start", id="NHC-BND-0072")])
de("NHC-DE-0049", "Hospital admission: discharge date", "Hospital admission: end", "NHC-VD-003",
   "The date the person was discharged.", layer="National core", steward=SPRS, bindings=[B("SPR", "Encounter.period.end", id="NHC-BND-0073")])
de("NHC-DE-0050", "Hospital admission: reason, text", "Hospital admission: reason", "NHC-VD-005",
   "Why the person was admitted.", layer="National core", status="Recorded", steward=SPRS,
   bindings=[B("SPR", "Encounter.reasonCode.text", fidelity="text", id="NHC-BND-0074")])
de("NHC-DE-0051", "Hospital admission: provider, name", "Hospital admission: provider", "NHC-VD-006",
   "The hospital the person was admitted to.", layer="National core", status="Recorded", steward=SPRS,
   bindings=[B("SPR", "Encounter.serviceProvider.display", fidelity="text", id="NHC-BND-0075")])

# Care team, practitioner, involvement ------------------------------------------
de("NHC-DE-0060", "Care team: name, text", "Care team: name", "NHC-VD-006", "The team's name.",
   bindings=[B("NCC-DB", "care_team.name", obligation="Mandatory", id="NHC-BND-0076"),
             B("NCC-FHIR", "CareTeam.participant.member.display", fidelity="text", id="NHC-BND-0077"),
             B("NCC-SPR", "CarePlan.contributor.display", fidelity="text", id="NHC-BND-0078")])
de("NHC-DE-0061", "Care team: short name, text", "Care team: short name", "NHC-VD-006", "An abbreviation for the team.",
   bindings=[B("NCC-DB", "care_team.short_name", id="NHC-BND-0079")])
de("NHC-DE-0062", "Care team: team type, local code", "Care team: team type", "NHC-VD-024",
   "The kind of service the team provides.", bindings=[B("NCC-DB", "care_team.team_type", id="NHC-BND-0080")])
de("NHC-DE-0063", "Care team: organisation, name", "Care team: organisation", "NHC-VD-006",
   "The employing or contracting organisation.", status="Recorded",
   guide="A live implementation should use the ODS organisation code.", bindings=[B("NCC-DB", "care_team.organisation", id="NHC-BND-0081")])
de("NHC-DE-0064", "Care team: sector, local code", "Care team: sector", "NHC-VD-025",
   "The sector the team belongs to.", bindings=[B("NCC-DB", "care_team.sector", id="NHC-BND-0082")])
de("NHC-DE-0065", "Practitioner: name, text", "Practitioner: name", "NHC-VD-002", "The practitioner's name.",
   bindings=[B("NCC-DB", "practitioner.name", id="NHC-BND-0083"), B("SPR-ACCESS", "X-SPR-User", fidelity="text", vd="", id="NHC-BND-0084")])
de("NHC-DE-0066", "Practitioner: role, text", "Practitioner: role", "NHC-VD-048", "The practitioner's job title.",
   status="Recorded", guide="Free text. A live implementation should use national RBAC job role codes.",
   bindings=[B("NCC-DB", "practitioner.role", id="NHC-BND-0085"), B("SPR-ACCESS", "X-SPR-User", fidelity="text", vd="", id="NHC-BND-0086")])
de("NHC-DE-0067", "Practitioner: care team, reference", "Practitioner: team membership", "NHC-VD-049",
   "The team the practitioner belongs to.", bindings=[B("NCC-DB", "practitioner.team_id", id="NHC-BND-0087"),
                                                     B("SPR-ACCESS", "X-SPR-Org", fidelity="text", vd="", id="NHC-BND-0088")])
de("NHC-DE-0070", "Team involvement: role, local code", "Team involvement: role", "NHC-VD-026",
   "The part the team plays in the person's care.",
   bindings=[B("NCC-DB", "team_involvement.role", id="NHC-BND-0089"), B("NCC-FHIR", "CareTeam.participant.role.text", fidelity="text", id="NHC-BND-0090"),
             B("NCC-SPR", "CarePlan.contributor.display", fidelity="text", id="NHC-BND-0091")])
de("NHC-DE-0071", "Team involvement: status, local code", "Team involvement: status", "NHC-VD-027",
   "Whether the team is still involved.",
   bindings=[B("NCC-DB", "team_involvement.status", id="NHC-BND-0092"),
             B("NCC-FHIR", "CareTeam.participant", fidelity="lossy", vd="",
               note="Only active involvements are exported, so discharged teams disappear from the history.", id="NHC-BND-0093")])
de("NHC-DE-0072", "Team involvement: start date", "Team involvement: start", "NHC-VD-003",
   "When the team became involved.", bindings=[B("NCC-DB", "team_involvement.start_date", id="NHC-BND-0094"),
                                              B("NCC-FHIR", "CareTeam.participant.period.start", id="NHC-BND-0095")])
de("NHC-DE-0073", "Team involvement: end date", "Team involvement: end", "NHC-VD-003",
   "When the team stopped being involved.", bindings=[B("NCC-DB", "team_involvement.end_date", id="NHC-BND-0096")])
de("NHC-DE-0074", "Team involvement: reason, text", "Team involvement: reason", "NHC-VD-006",
   "Why the team is involved.", bindings=[B("NCC-DB", "team_involvement.reason", id="NHC-BND-0097")])
de("NHC-DE-0075", "Team involvement: care team, reference", "Team involvement: team", "NHC-VD-049",
   "Which team is involved.", bindings=[B("NCC-DB", "team_involvement.team_id", id="NHC-BND-0098")])

# Care plan ---------------------------------------------------------------------
de("NHC-DE-0080", "Care plan: what matters to me, text", "Care plan: what matters to me", "NHC-VD-005",
   "What matters most to the person, in their own words.", layer="National core",
   reference="Personalised care and support planning; PRSB standards for personalised care and support plans",
   bindings=[B("NCC-DB", "care_plan.what_matters", id="NHC-BND-0099"), B("NCC-FHIR", "CarePlan.description", id="NHC-BND-0100"),
             B("NCC-SPR", "CarePlan.description", id="NHC-BND-0101")])
de("NHC-DE-0081", "Care plan: status, local code", "Care plan: status", "NHC-VD-028",
   "Whether the plan has been agreed with the person.", bindings=[B("NCC-DB", "care_plan.status", obligation="Mandatory", id="NHC-BND-0102")])
de("NHC-DE-0082", "Care plan: status, FHIR request status code", "Care plan: status", "NHC-VD-029",
   "The plan's status as a FHIR request status.", layer="National core", status="Standard", steward=NAT,
   bindings=[B("NCC-FHIR", "CarePlan.status", fidelity="mapped", value_map="NHC-VM-02", id="NHC-BND-0103"),
             B("NCC-SPR", "CarePlan.status", fidelity="mapped", value_map="NHC-VM-02", id="NHC-BND-0104")])
de("NHC-DE-0083", "Care plan: date agreed", "Care plan: agreement", "NHC-VD-003",
   "When the plan was agreed with the person.",
   bindings=[B("NCC-DB", "care_plan.agreed_date", id="NHC-BND-0105"),
             B("NCC-FHIR", "CarePlan.period.start", fidelity="approximate", note="Period start is when the plan applies from.", id="NHC-BND-0106"),
             B("NCC-SPR", "CarePlan.period.start", fidelity="approximate", id="NHC-BND-0107")])
de("NHC-DE-0084", "Care plan: review date", "Care plan: review", "NHC-VD-003",
   "When the plan should next be reviewed.",
   bindings=[B("NCC-DB", "care_plan.review_date", id="NHC-BND-0108"),
             B("NCC-FHIR", "CarePlan.period.end", fidelity="approximate",
               note="Period end means the plan stops applying, not that it should be reviewed.", id="NHC-BND-0109"),
             B("NCC-SPR", "CarePlan.period.end", fidelity="approximate", id="NHC-BND-0110")])
de("NHC-DE-0085", "Care plan: advance care plan in place indicator", "Care plan: advance care planning", "NHC-VD-007",
   "Whether the person has an advance care plan.",
   bindings=[B("NCC-DB", "care_plan.advance_care_plan", id="NHC-BND-0111"), B("NCC-FHIR", "CarePlan.note.text", fidelity="text", id="NHC-BND-0112"),
             B("NCC-SPR", "CarePlan.note.text", fidelity="text", id="NHC-BND-0113")])
de("NHC-DE-0086", "Care plan: ReSPECT form completed indicator", "Care plan: ReSPECT", "NHC-VD-007",
   "Whether a ReSPECT form has been completed.", reference="ReSPECT (Recommended Summary Plan for Emergency Care and Treatment)",
   bindings=[B("NCC-DB", "care_plan.respect_form", id="NHC-BND-0114"), B("NCC-FHIR", "CarePlan.note.text", fidelity="text", id="NHC-BND-0115"),
             B("NCC-SPR", "CarePlan.note.text", fidelity="text", id="NHC-BND-0116")])
de("NHC-DE-0087", "Care plan: preferred place of death, local code", "Care plan: preferred place of death", "NHC-VD-032",
   "Where the person would prefer to die, if discussed.", reference="Neighbourhood Health Framework, Goal 1 (dying in a place of choosing)",
   bindings=[B("NCC-DB", "care_plan.preferred_place_of_death", id="NHC-BND-0117"), B("NCC-FHIR", "CarePlan.note.text", fidelity="text", id="NHC-BND-0118"),
             B("NCC-SPR", "CarePlan.note.text", fidelity="text", id="NHC-BND-0119")])
de("NHC-DE-0088", "Care plan: SPR version, number", "Care plan: SPR version", "NHC-VD-046",
   "The version the SPR assigned to the plan when it was last published.",
   bindings=[B("NCC-DB", "care_plan.spr_version", id="NHC-BND-0120")])
de("NHC-DE-0089", "Care plan: SPR publication date and time", "Care plan: SPR publication", "NHC-VD-004",
   "When the plan was last published to the SPR.", bindings=[B("NCC-DB", "care_plan.spr_published_at", id="NHC-BND-0121")])
de("NHC-DE-0090", "Care plan: last updated date and time", "Care plan: last update", "NHC-VD-004",
   "When the plan was last changed in the neighbourhood application.", bindings=[B("NCC-DB", "care_plan.updated_at", id="NHC-BND-0122")])
de("NHC-DE-0091", "Patient contribution: what matters to me, text", "Patient contribution: what matters to me",
   "NHC-VD-005", "A statement of what matters, written by the person in their own record.", layer="National core",
   steward=SPRS, guide="Held by the SPR. The neighbourhood team sees it and may adopt it into the plan.",
   bindings=[B("NCC-LOGIC", "app.spr_client.pending_patient_update", obligation="Derived", id="NHC-BND-0123")])
de("NHC-DE-0095", "Care plan goal: description, text", "Care plan goal: description", "NHC-VD-006",
   "What the goal is.", bindings=[B("NCC-DB", "care_plan_goal.description", id="NHC-BND-0124"),
                                  B("NCC-FHIR", "Goal.description.text", id="NHC-BND-0125"),
                                  B("NCC-SPR", "CarePlan.contained.description.text", id="NHC-BND-0126")])
de("NHC-DE-0096", "Care plan goal: owning team, reference", "Care plan goal: owner", "NHC-VD-049",
   "The team responsible for the goal.",
   bindings=[B("NCC-DB", "care_plan_goal.owner_team_id", id="NHC-BND-0127"), B("NCC-FHIR", "Goal.note.text", fidelity="text", id="NHC-BND-0128"),
             B("NCC-SPR", "CarePlan.contained.note.text", fidelity="text", id="NHC-BND-0129")])
de("NHC-DE-0097", "Care plan goal: target date", "Care plan goal: target", "NHC-VD-003",
   "When the goal should be achieved.", bindings=[B("NCC-DB", "care_plan_goal.target_date", id="NHC-BND-0130"),
                                                 B("NCC-FHIR", "Goal.target.dueDate", id="NHC-BND-0131"),
                                                 B("NCC-SPR", "CarePlan.contained.target.dueDate", id="NHC-BND-0132")])
de("NHC-DE-0098", "Care plan goal: status, local code", "Care plan goal: status", "NHC-VD-030",
   "Progress against the goal.",
   bindings=[B("NCC-DB", "care_plan_goal.status", id="NHC-BND-0133"),
             B("NCC-FHIR", "Goal.achievementStatus.coding.code", fidelity="mapped", vd="NHC-VD-031", value_map="NHC-VM-03", version="2", id="NHC-BND-0134"),
             B("NCC-SPR", "CarePlan.contained.achievementStatus.coding.code", fidelity="mapped", vd="NHC-VD-031",
               value_map="NHC-VM-03", id="NHC-BND-0135")])

# Referral, task, contact, MDT ----------------------------------------------------
de("NHC-DE-0100", "Referral: urgency, local code", "Referral: urgency", "NHC-VD-033",
   "How quickly the referrer needs a response.",
   bindings=[B("NCC-DB", "referral.urgency", id="NHC-BND-0136"),
             B("NCC-FHIR", "ServiceRequest.priority", fidelity="approximate", vd="NHC-VD-034", value_map="NHC-VM-04", id="NHC-BND-0137")])
de("NHC-DE-0101", "Referral: status, local code", "Referral: status", "NHC-VD-035",
   "Where the referral is in its life cycle.",
   bindings=[B("NCC-DB", "referral.status", id="NHC-BND-0138"),
             B("NCC-FHIR", "ServiceRequest.status", fidelity="lossy", vd="NHC-VD-029", value_map="NHC-VM-05", id="NHC-BND-0139")])
de("NHC-DE-0102", "Referral: reason, text", "Referral: reason", "NHC-VD-005", "Why the referral is being made.",
   bindings=[B("NCC-DB", "referral.reason", obligation="Mandatory", id="NHC-BND-0140"), B("NCC-FHIR", "ServiceRequest.reasonCode.text", id="NHC-BND-0141")])
de("NHC-DE-0103", "Referral: referring team, reference", "Referral: referrer", "NHC-VD-049",
   "The team making the referral.", bindings=[B("NCC-DB", "referral.from_team_id", id="NHC-BND-0142"),
                                             B("NCC-FHIR", "ServiceRequest.requester.display", fidelity="text", id="NHC-BND-0143")])
de("NHC-DE-0104", "Referral: receiving team, reference", "Referral: recipient", "NHC-VD-049",
   "The team asked to help.", bindings=[B("NCC-DB", "referral.to_team_id", id="NHC-BND-0144"),
                                       B("NCC-FHIR", "ServiceRequest.performer.display", fidelity="text", id="NHC-BND-0145")])
de("NHC-DE-0105", "Referral: date and time made", "Referral: timing", "NHC-VD-004", "When the referral was made.",
   bindings=[B("NCC-DB", "referral.created_at", id="NHC-BND-0146"), B("NCC-FHIR", "ServiceRequest.authoredOn", id="NHC-BND-0147")])
de("NHC-DE-0106", "Referral: response date and time", "Referral: response", "NHC-VD-004",
   "When the receiving team responded.", bindings=[B("NCC-DB", "referral.responded_at", id="NHC-BND-0148")])
de("NHC-DE-0107", "Referral: response note, text", "Referral: response", "NHC-VD-005",
   "The receiving team's response.", bindings=[B("NCC-DB", "referral.response_note", id="NHC-BND-0149")])
de("NHC-DE-0110", "Task: description, text", "Task: description", "NHC-VD-006", "What needs to be done.",
   bindings=[B("NCC-DB", "task.title", id="NHC-BND-0150"), B("NCC-FHIR", "Task.description", id="NHC-BND-0151")])
de("NHC-DE-0111", "Task: owning team, reference", "Task: owner", "NHC-VD-049", "The team responsible.",
   bindings=[B("NCC-DB", "task.team_id", id="NHC-BND-0152"), B("NCC-FHIR", "Task.owner.display", fidelity="text", id="NHC-BND-0153")])
de("NHC-DE-0112", "Task: assigned practitioner, reference", "Task: assignee", "NHC-VD-049",
   "The individual the task is assigned to, if any.",
   bindings=[B("NCC-DB", "task.assignee_id", id="NHC-BND-0154"),
             B("NCC-FHIR", "Task.owner.display", fidelity="lossy", vd="",
               note="Owner holds the practitioner if assigned, otherwise the team, so one element carries two concepts.", id="NHC-BND-0155")])
de("NHC-DE-0113", "Task: due date", "Task: due", "NHC-VD-003", "When the task should be done.",
   bindings=[B("NCC-DB", "task.due_date", id="NHC-BND-0156"), B("NCC-FHIR", "Task.restriction.period.end", id="NHC-BND-0157")])
de("NHC-DE-0114", "Task: status, local code", "Task: status", "NHC-VD-036", "Whether the task is outstanding.",
   bindings=[B("NCC-DB", "task.status", id="NHC-BND-0158"),
             B("NCC-FHIR", "Task.status", fidelity="mapped", vd="NHC-VD-037", value_map="NHC-VM-06", id="NHC-BND-0159")])
de("NHC-DE-0115", "Task: origin, local code", "Task: origin", "NHC-VD-038", "What gave rise to the task.",
   bindings=[B("NCC-DB", "task.source", id="NHC-BND-0160")])
de("NHC-DE-0120", "Contact: contact type, local code", "Contact: mode", "NHC-VD-039", "How the contact took place.",
   bindings=[B("NCC-DB", "contact.contact_type", id="NHC-BND-0161")])
de("NHC-DE-0121", "Contact: date and time", "Contact: timing", "NHC-VD-004", "When the contact took place.",
   bindings=[B("NCC-DB", "contact.occurred_at", id="NHC-BND-0162")])
de("NHC-DE-0122", "Contact: summary, text", "Contact: summary", "NHC-VD-005", "What happened and what was agreed.",
   bindings=[B("NCC-DB", "contact.summary", id="NHC-BND-0163")])
de("NHC-DE-0123", "Contact: practitioner, reference", "Contact: practitioner", "NHC-VD-049",
   "Who had the contact.", bindings=[B("NCC-DB", "contact.practitioner_id", id="NHC-BND-0164")])
de("NHC-DE-0130", "MDT meeting: date and time", "MDT meeting: timing", "NHC-VD-004", "When the meeting takes place.",
   bindings=[B("NCC-DB", "mdt_meeting.scheduled_for", id="NHC-BND-0165")])
de("NHC-DE-0131", "MDT meeting: status, local code", "MDT meeting: status", "NHC-VD-050",
   "Whether the meeting has taken place.", bindings=[B("NCC-DB", "mdt_meeting.status", id="NHC-BND-0166")])
de("NHC-DE-0132", "MDT case review: reason for discussion, text", "MDT case review: reason", "NHC-VD-006",
   "Why the person is being discussed.", bindings=[B("NCC-DB", "mdt_case.reason", id="NHC-BND-0167")])
de("NHC-DE-0133", "MDT case review: discussion, text", "MDT case review: discussion", "NHC-VD-005",
   "A summary of the discussion.", bindings=[B("NCC-DB", "mdt_case.discussion", id="NHC-BND-0168")])
de("NHC-DE-0134", "MDT case review: outcome, text", "MDT case review: outcome", "NHC-VD-005",
   "What the MDT decided.", bindings=[B("NCC-DB", "mdt_case.outcome", id="NHC-BND-0169")])
de("NHC-DE-0135", "MDT case review: status, local code", "MDT case review: status", "NHC-VD-047",
   "Whether the case has been discussed.", bindings=[B("NCC-DB", "mdt_case.status", id="NHC-BND-0170")])

# Governance and provenance -----------------------------------------------------------
de("NHC-DE-0140", "Access decision: legitimate relationship basis, local code", "Access decision: basis", "NHC-VD-040",
   "The relationship that justifies a practitioner seeing a person's record for direct care.", sensitivity="Governance",
   guide="Computed by the neighbourhood application and asserted to the SPR on every request.",
   bindings=[B("NCC-LOGIC", "app.services.access_basis", obligation="Derived", id="NHC-BND-0171"),
             B("SPR-ACCESS", "X-SPR-Legitimate-Relationship", obligation="Mandatory", vd="", id="NHC-BND-0172")])
de("NHC-DE-0141", "Access decision: SPR access tier, code", "Access decision: tier", "NHC-VD-041",
   "The tier that decides which record items the practitioner may see.", layer="National core", steward=SPRS,
   sensitivity="Governance", guide="Derived locally from team type and sector. A live service would use CIS2 RBAC codes.",
   bindings=[B("NCC-LOGIC", "app.spr_client.tier_for", obligation="Derived", id="NHC-BND-0173"),
             B("SPR-ACCESS", "X-SPR-Role-Tier", obligation="Mandatory", vd="", id="NHC-BND-0174")])
de("NHC-DE-0142", "Emergency access: reason, text", "Emergency access: reason", "NHC-VD-005",
   "Why the practitioner overrode the restriction.", sensitivity="Governance",
   bindings=[B("NCC-DB", "access_grant.reason", obligation="Mandatory", id="NHC-BND-0175")])
de("NHC-DE-0143", "Emergency access: expiry date and time", "Emergency access: expiry", "NHC-VD-004",
   "When the override lapses.", sensitivity="Governance", bindings=[B("NCC-DB", "access_grant.expires_at", id="NHC-BND-0176")])
de("NHC-DE-0144", "Emergency access: granted date and time", "Emergency access: start", "NHC-VD-004",
   "When the override was granted.", sensitivity="Governance", bindings=[B("NCC-DB", "access_grant.granted_at", id="NHC-BND-0177")])
de("NHC-DE-0145", "Audit event: date and time", "Audit event: timing", "NHC-VD-004", "When the action occurred.",
   sensitivity="Governance", bindings=[B("NCC-DB", "audit_event.at", id="NHC-BND-0178")])
de("NHC-DE-0146", "Audit event: action, text", "Audit event: action", "NHC-VD-006", "What was done.",
   sensitivity="Governance", bindings=[B("NCC-DB", "audit_event.action", id="NHC-BND-0179")])
de("NHC-DE-0147", "Audit event: detail, text", "Audit event: detail", "NHC-VD-005", "Supporting detail.",
   sensitivity="Governance", bindings=[B("NCC-DB", "audit_event.detail", id="NHC-BND-0180")])
de("NHC-DE-0148", "Audit event: break-glass indicator", "Audit event: break-glass", "NHC-VD-007",
   "Whether the action relied on emergency access.", sensitivity="Governance",
   bindings=[B("NCC-DB", "audit_event.break_glass", id="NHC-BND-0181")])
de("NHC-DE-0150", "Record item: data quality flag, code", "Record item: data quality", "NHC-VD-042",
   "A flag the SPR attaches to an item when federating differently coded sources.", layer="National core",
   steward=SPRS, sensitivity="Non-personal", bindings=[B("SPR", "Condition.meta.tag.code", id="NHC-BND-0182")])
de("NHC-DE-0151", "Record item: source system, URI", "Record item: provenance", "NHC-VD-043",
   "The source system that supplied the item.", layer="National core", steward=SPRS, sensitivity="Non-personal",
   bindings=[B("SPR", "*.meta.source", obligation="Mandatory", id="NHC-BND-0183")])
de("NHC-DE-0160", "Neighbourhood: name, text", "Neighbourhood: name", "NHC-VD-006", "The neighbourhood's name.",
   sensitivity="Non-personal", bindings=[B("NCC-DB", "neighbourhood.name", id="NHC-BND-0184")])
de("NHC-DE-0161", "Neighbourhood: code", "Neighbourhood: code", "NHC-VD-051", "A short code for the neighbourhood.",
   sensitivity="Non-personal", bindings=[B("NCC-DB", "neighbourhood.code", id="NHC-BND-0185")])

# Event notifications ------------------------------------------------------------------
de("NHC-DE-0170", "Event notification: identifier", "Event notification: identifier", "NHC-VD-054",
   "The unique identifier of the event, used by subscribers to discard duplicates.", layer="National core", steward=SPRS,
   sensitivity="Non-personal", bindings=[B("EVENTS", "id", obligation="Mandatory", fidelity="exact", id="NHC-BND-0186"), B("NCC-DB", "event_inbox.event_id", fidelity="exact", id="NHC-BND-0187")])
de("NHC-DE-0171", "Event notification: event type, code", "Event notification: type", "NHC-VD-052",
   "What happened.", layer="National core", steward=SPRS, sensitivity="Non-personal",
   bindings=[B("EVENTS", "type", obligation="Mandatory", fidelity="exact", id="NHC-BND-0188"), B("NCC-DB", "event_inbox.event_type", fidelity="exact", id="NHC-BND-0189")])
de("NHC-DE-0172", "Event notification: occurred date and time", "Event notification: timing", "NHC-VD-004",
   "When the event happened, as stated by the publisher.", layer="National core", steward=SPRS,
   bindings=[B("EVENTS", "time", obligation="Mandatory", id="NHC-BND-0190"), B("NCC-DB", "event_inbox.occurred_at", id="NHC-BND-0191")])
de("NHC-DE-0173", "Event notification: source, URI", "Event notification: source", "NHC-VD-043",
   "The system that published the event.", layer="National core", steward=SPRS, sensitivity="Non-personal",
   bindings=[B("EVENTS", "source", obligation="Mandatory", id="NHC-BND-0192"), B("NCC-DB", "event_inbox.source", id="NHC-BND-0193")])
de("NHC-DE-0174", "Event notification: detail locator, URI", "Event notification: detail locator", "NHC-VD-055",
   "Where a subscriber with a legitimate relationship can retrieve the detail.", layer="National core", steward=SPRS,
   guide="The neighbourhood application stores the locator but does not follow it with system credentials.",
   bindings=[B("EVENTS", "dataref", id="NHC-BND-0194"), B("NCC-DB", "event_inbox.dataref", id="NHC-BND-0195")])
de("NHC-DE-0175", "Event notification: processing status, local code", "Event notification: processing status",
   "NHC-VD-053", "What the neighbourhood application did with the event.", bindings=[B("NCC-DB", "event_inbox.status", id="NHC-BND-0196")])
de("NHC-DE-0176", "Event notification: action taken, text", "Event notification: action", "NHC-VD-005",
   "The tasks, MDT listings and updates the event produced.", bindings=[B("NCC-DB", "event_inbox.action_taken", id="NHC-BND-0197")])
de("NHC-DE-0177", "Event notification: received date and time", "Event notification: receipt", "NHC-VD-004",
   "When the neighbourhood application received the event.", bindings=[B("NCC-DB", "event_inbox.received_at", id="NHC-BND-0198")])

# Condition reconciliation and assessment currency (added in the semantic assurance iteration) -------------
de("NHC-DE-0180", "Condition reconciliation: source diagnosis, code", "Condition reconciliation: source diagnosis", "NHC-VD-006",
   "The diagnosis code exactly as the source recorded it, in its own code system. Never altered.",
   bindings=[B("NCC-DB", "condition_reconciliation.source_code", fidelity="exact", id="NHC-BND-0200"),
             B("NCC-DB", "condition_reconciliation.source_system", fidelity="exact", id="NHC-BND-0201"),
             B("NCC-DB", "condition_reconciliation.source_display", fidelity="exact", id="NHC-BND-0202"),
             B("NCC-DB", "condition_reconciliation.source_resource_id", fidelity="exact", id="NHC-BND-0203"),
             B("NCC-DB", "condition_reconciliation.source_organisation", fidelity="text", id="NHC-BND-0204")])
de("NHC-DE-0181", "Condition reconciliation: proposed national code, SNOMED CT", "Condition reconciliation: proposed national code",
   "NHC-VD-017", "The SNOMED CT concept a hospital diagnosis would become in the neighbourhood record, native or mapped.",
   bindings=[B("NCC-DB", "condition_reconciliation.proposed_code", fidelity="mapped", id="NHC-BND-0205"),
             B("NCC-DB", "condition_reconciliation.proposed_display", vd="", id="NHC-BND-0206")])
de("NHC-DE-0182", "Condition reconciliation: mapping provenance", "Condition reconciliation: mapping provenance", "NHC-VD-060",
   "How the proposed code was derived: equivalence, concept map and version, and whether from live or cached evidence.",
   bindings=[B("NCC-DB", "condition_reconciliation.mapping_equivalence", fidelity="exact", id="NHC-BND-0207"),
             B("NCC-DB", "condition_reconciliation.mapping_artefact", vd="", id="NHC-BND-0208"),
             B("NCC-DB", "condition_reconciliation.mapping_evidence", vd="", id="NHC-BND-0209")])
de("NHC-DE-0183", "Derived value: terminology release", "Derived value: terminology release", "NHC-VD-056",
   "The terminology release a derived mapping or classification was produced under, so a later release can trigger "
   "reassessment rather than silent overwriting.",
   bindings=[B("NCC-DB", "condition_reconciliation.terminology_release", fidelity="exact", id="NHC-BND-0210"),
             B("NCC-DB", "condition.terminology_release", fidelity="exact", id="NHC-BND-0211")])
de("NHC-DE-0184", "Condition reconciliation: duplicate assessment, code", "Condition reconciliation: duplicate assessment",
   "NHC-VD-059", "Outcome of the duplicate assessment for this diagnosis. 'unknown' is not 'none-found'.",
   bindings=[B("NCC-DB", "condition_reconciliation.duplicate_assessment", fidelity="exact", id="NHC-BND-0212")])
de("NHC-DE-0185", "Condition reconciliation: category, local code", "Condition reconciliation: category", "NHC-VD-021",
   "Priority condition group established by value set membership. Empty when it could not be established: no default.",
   bindings=[B("NCC-DB", "condition_reconciliation.category", fidelity="exact", id="NHC-BND-0213")])
de("NHC-DE-0186", "Condition reconciliation: decision status", "Condition reconciliation: decision", "NHC-VD-058",
   "The non-compensatory decision under the reconciliation policy, and the policy version applied.",
   bindings=[B("NCC-DB", "condition_reconciliation.decision_status", fidelity="exact", id="NHC-BND-0214"),
             B("NCC-DB", "condition_reconciliation.policy_version", vd="", id="NHC-BND-0215"),
             B("NCC-DB", "condition_reconciliation.reasons", fidelity="text", id="NHC-BND-0216"),
             B("NCC-DB", "condition_reconciliation.evidence_json", fidelity="text", note="The full evidence record.", id="NHC-BND-0217"),
             B("NCC-DB", "condition_reconciliation.reviewer_note", fidelity="text", id="NHC-BND-0218")])
de("NHC-DE-0187", "Condition reconciliation: status, local code", "Condition reconciliation: status", "NHC-VD-057",
   "Where the diagnosis is in reconciliation.", bindings=[B("NCC-DB", "condition_reconciliation.status", fidelity="exact", id="NHC-BND-0219")])
de("NHC-DE-0188", "Condition reconciliation: timing", "Condition reconciliation: timing", "NHC-VD-004",
   "When the evidence was last assessed and when a practitioner decided.",
   bindings=[B("NCC-DB", "condition_reconciliation.assessed_at", fidelity="exact", id="NHC-BND-0220"),
             B("NCC-DB", "condition_reconciliation.decided_at", fidelity="exact", id="NHC-BND-0221")])
de("NHC-DE-0189", "Task: acknowledgement date and time", "Task: acknowledgement", "NHC-VD-004",
   "When the assigned team acknowledged the task. Distinct from creation and completion.",
   bindings=[B("NCC-DB", "task.acknowledged_at", fidelity="exact", id="NHC-BND-0222")])
de("NHC-DE-0190", "Task: completion date and time", "Task: completion", "NHC-VD-004", "When the task was completed.",
   bindings=[B("NCC-DB", "task.completed_at", fidelity="exact", id="NHC-BND-0223")])
de("NHC-DE-0191", "Task: outcome, text", "Task: outcome", "NHC-VD-005",
   "What was done. Required when the task was raised by an event, so completion is not read from a status change alone.",
   bindings=[B("NCC-DB", "task.outcome", fidelity="text", id="NHC-BND-0224")])
de("NHC-DE-0192", "Event notification: assignment and escalation date and time", "Event notification: accountability",
   "NHC-VD-004", "When a task was assigned for the event, and when it was escalated for not being acknowledged.",
   bindings=[B("NCC-DB", "event_inbox.assigned_at", fidelity="exact", id="NHC-BND-0225"),
             B("NCC-DB", "event_inbox.escalated_at", fidelity="exact", id="NHC-BND-0226")])

# Data element concepts are derived from the elements, so each is registered once.
DATA_ELEMENT_CONCEPTS: list[DataElementConcept] = []
for _e in DATA_ELEMENTS:
    if not any(d.name == _e.dec for d in DATA_ELEMENT_CONCEPTS):
        _oc, _, _prop = _e.dec.partition(": ")
        DATA_ELEMENT_CONCEPTS.append(DataElementConcept(f"NHC-DEC-{len(DATA_ELEMENT_CONCEPTS) + 1:03d}", _e.dec, _OC[_oc],
                                                        _prop, _DEC_DEF.get(_e.dec, _e.definition)))
_DEC = {d.name: d.id for d in DATA_ELEMENT_CONCEPTS}
for _e in DATA_ELEMENTS:
    _e.dec = _DEC[_e.dec]

# --------------------------------------------------------------------------- value maps

R_ = ValueMapRow
VALUE_MAPS = [
    ValueMap("NHC-VM-01", "Sex (local) to administrative gender (FHIR)", "NHC-VD-008", "NHC-VD-009",
             [R_("Female", "female", "approximate", "Sex and administrative gender are different concepts."),
              R_("Male", "male", "approximate", "Sex and administrative gender are different concepts."),
              R_("Unknown", "unknown", "equivalent")], LOCAL,
             "Used by the neighbourhood FHIR export. Registered so that the conflation is visible rather than hidden."),
    ValueMap("NHC-VM-02", "Care plan status (local) to request status (FHIR)", "NHC-VD-028", "NHC-VD-029",
             [R_("Draft", "draft", "equivalent"),
              R_("Agreed", "active", "approximate", "Agreed concerns the person's consent; active concerns whether the plan is in force.")],
             LOCAL),
    ValueMap("NHC-VM-03", "Goal status (local) to goal achievement (FHIR)", "NHC-VD-030", "NHC-VD-031",
             [R_("Not started", "", "no equivalent", "No achievement status applies before work starts; lifecycleStatus 'planned' is used instead."),
              R_("In progress", "in-progress", "equivalent"), R_("Achieved", "achieved", "equivalent")], LOCAL),
    ValueMap("NHC-VM-04", "Referral urgency (local) to request priority (FHIR)", "NHC-VD-033", "NHC-VD-034",
             [R_("Routine", "routine", "equivalent"),
              R_("Soon", "urgent", "approximate", "FHIR has no value between routine and urgent."),
              R_("Urgent", "asap", "approximate")], LOCAL),
    ValueMap("NHC-VM-05", "Referral status (local) to request status (FHIR)", "NHC-VD-035", "NHC-VD-029",
             [R_("Pending", "active", "wider", "Pending and Accepted both become active, so a receiver cannot tell them apart."),
              R_("Accepted", "active", "wider", "See Pending."),
              R_("Declined", "revoked", "approximate", "Revoked implies the requester withdrew it."),
              R_("Completed", "completed", "equivalent")], LOCAL),
    ValueMap("NHC-VM-06", "Task status (local) to task status (FHIR)", "NHC-VD-036", "NHC-VD-037",
             [R_("Open", "ready", "approximate"), R_("Done", "completed", "equivalent")], LOCAL),
    ValueMap("NHC-VM-07", "ICD-10 to SNOMED CT (illustrative)", "NHC-VD-018", "NHC-VD-017",
             [R_(f"{icd} {ICD_DISPLAY[icd]}", f"{sct} {disp}",
                 {"equivalent": "equivalent", "source is narrower than target": "narrower",
                  "source is broader than target": "wider"}[rel])
              for icd, (sct, disp, rel) in CONCEPT_MAP.items()], SPRS,
             "Held in the terminology service as ConceptMap icd10-to-snomed and applied by the SPR at query time. "
             "Equivalence here is read from the source; the FHIR ConceptMap uses the R4 convention, read from the target. "
             "Illustrative only: not the NHS England published map."),
    ValueMap("NHC-VM-08", "Riverside General local codes to SNOMED CT", "NHC-VD-019", "NHC-VD-017",
             [R_(f"{c} {d}", f"{LOCAL_MAP[c][0]} {LOCAL_MAP[c][1]}" if c in LOCAL_MAP else "",
                 "equivalent" if c in LOCAL_MAP else "no equivalent",
                 "" if c in LOCAL_MAP else "No national concept agreed; raised with the hospital.")
              for c, d in LOCAL_CODES], "Terminology service (simulated)",
             "Held in the terminology service as ConceptMap riverside-general-to-snomed."),
]

# --------------------------------------------------------------------------- decision contexts

from .model import ServiceDependency as SD  # noqa: E402

# --------------------------------------------------------------------------- service dependencies
# Technical operations decisions rely on. Registered as metadata so that a failed service or a changed artefact can be
# traced to the decisions it affects, and back.
TERM_OWNER = "Terminology service (simulated)"
SERVICE_NAMES = {"DB": "Neighbourhood database", "SPR": "Simulated SPR", "TERM": "Terminology service",
                 "EVENTS": "Event notification service", "PDS": "Personal Demographics Service (not connected)"}
DEPENDENCIES = [
    SD("NHC-DEP-01", "DB", "SQL read of the neighbourhood record", "Neighbourhood schema (NCC-DB)", "Current schema",
       "mandatory", "None", "Not cached", "No neighbourhood measure can be computed.", "Re-run the assessment.", LOCAL),
    SD("NHC-DEP-02", "SPR", "GET Patient/$summary", "SPR summary Bundle", "Any", "mandatory",
       "Neighbourhood data only, with the limitation shown", "Not cached", "SPR-derived measures are unavailable.",
       "Re-run the assessment.", SPRS),
    SD("NHC-DEP-03", "TERM", "CodeSystem/$validate-code", "CodeSystem/snomed-subset", "Release in use", "mandatory",
       "Compatible cached result within its permitted age", "Validate: 1 hour by default, same release only",
       "Code-system membership cannot be established; check digits alone do not establish it.",
       "Revalidate after restoration or release change.", TERM_OWNER),
    SD("NHC-DEP-04", "TERM", "ConceptMap/$translate", "ConceptMap/riverside-general-to-snomed", "Version assessed (1.0.0)",
       "mandatory", "Compatible cached translation within its permitted age", "Translate: 30 minutes by default, same release only",
       "New local hospital codes cannot be translated; mapping status unknown, not absent.",
       "Retranslate; flag derived values produced under an earlier version.", TERM_OWNER),
    SD("NHC-DEP-05", "TERM", "ConceptMap/$translate", "ConceptMap/icd10-to-snomed", "Version assessed (1.0.0)", "mandatory",
       "Compatible cached translation within its permitted age", "Translate: 30 minutes by default, same release only",
       "ICD-10 diagnoses cannot be translated; mapping status unknown.", "Retranslate after restoration.", TERM_OWNER),
    SD("NHC-DEP-06", "TERM", "CodeSystem/$subsumes", "CodeSystem/snomed-subset", "Release in use", "mandatory",
       "Compatible cached result, otherwise duplicate status unknown", "Subsumes: 30 minutes by default, same release only",
       "Duplicate assessment cannot complete; never treated as 'no duplicate'.", "Reassess pending diagnoses.", TERM_OWNER),
    SD("NHC-DEP-07", "TERM", "ValueSet/$validate-code", "ValueSet/condition-group-*", "Release in use", "mandatory",
       "Compatible cached membership; never a default category", "Validate: 1 hour by default, same release only",
       "New conditions cannot be classified; cohort update deferred.", "Reclassify pending conditions.", TERM_OWNER),
    SD("NHC-DEP-08", "TERM", "CodeSystem/$validate-code", "CodeSystem/loinc-subset", "Release in use", "mandatory",
       "Compatible cached result within its permitted age", "Validate: 1 hour by default", "LOINC membership unknown.",
       "Revalidate.", TERM_OWNER),
    SD("NHC-DEP-09", "EVENTS", "GET /events (event log)", "Event log", "Any", "mandatory", "None",
       "Not cached", "Delivery cannot be assessed: reported as unavailable, not as no events.", "Re-run the assessment.", SPRS),
    SD("NHC-DEP-10", "EVENTS", "Webhook delivery to /events/inbox", "Subscription for the neighbourhood practices", "Any",
       "mandatory", "Lead professionals check SPR admissions at the daily huddle", "Not applicable",
       "Admissions and discharges are not notified.", "Redeliver from the event service's delivery log.", SPRS),
    SD("NHC-DEP-11", "SPR", "SPR access audit", "SPR access log", "Any", "conditional", "Local audit trail",
       "Not cached", "Relationship assertion cannot be evidenced from the SPR side.", "Re-run.", SPRS),
    SD("NHC-DEP-12", "PDS", "Trace and verify NHS number", "Personal Demographics Service", "Not connected", "mandatory",
       "None in the proof of concept", "Not applicable", "Identity cannot be verified.", "Connect PDS in a live service.", NAT),
]
DEP = {d.id: d for d in DEPENDENCIES}

# --------------------------------------------------------------------------- decision contexts
# Criticality classifications are proposed starting points for the demonstration and would need domain review
# before use in a real setting.
POP, INST, PROC = "Caseload or population", "Individual decision instance", "Process"

DECISION_CONTEXTS = [
    DecisionContext("NHC-DC-01", "Caseload risk stratification", "Weekly caseload review and MDT listing",
                    "Ranks the neighbourhood caseload so the team can focus proactive care on the people most at risk.",
                    LOCAL, ["NHC-DE-0015", "NHC-DE-0030", "NHC-DE-0014", "NHC-DE-0013", "NHC-DE-0012", "NHC-DE-0018",
                            "NHC-DE-0011"], ["NHC-DE-0022", "NHC-DE-0021"],
                    [R("R1", "eFI category recorded for everyone on the caseload", 100, "efi_recorded", ["NHC-DE-0015"],
                       criticality="mandatory", bindings=["NHC-BND-0037"], services=["NHC-DEP-01"],
                       rationale="The score cannot rank someone whose frailty input is missing.",
                       failure_consequence="People without a frailty input are ranked too low."),
                     R("R2", "Condition codes have valid SNOMED CT identifier check digits", 100, "local_sctid_valid",
                       ["NHC-DE-0030"], criticality="desirable", bindings=["NHC-BND-0046"], services=["NHC-DEP-01"],
                       rationale="A syntax check catches keying errors. It does not establish that the code exists.",
                       failure_consequence="Malformed codes would also fail membership."),
                     R("R3", "Condition codes are members of the SNOMED CT release in use", 100, "local_sct_member",
                       ["NHC-DE-0030"], criticality="mandatory", bindings=["NHC-BND-0046", "NHC-BND-0049"],
                       services=["NHC-DEP-01", "NHC-DEP-03"], evidence="Live or compatible cached $validate-code",
                       rationale="Condition groups and cohorts are derived from codes; an unknown code silently drops out.",
                       failure_consequence="Cohorts and condition groups may be wrong."),
                     R("R4", "Locally recorded admission counts agree with SPR admissions", 95, "admissions_agree",
                       ["NHC-DE-0018", "NHC-DE-0048"], criticality="conditional", services=["NHC-DEP-01", "NHC-DEP-02"],
                       mitigation="Check SPR admissions for each listed person at the MDT before relying on the rank.",
                       failure_consequence="Recent admissions may be under-weighted."),
                     R("R5", "Frailty input uses the current national measure", None, "", ["NHC-DE-0015", "NHC-DE-0016"],
                       method="qualitative", criticality="conditional", bindings=["NHC-BND-0037"], max_evidence_age_days=180,
                       mitigation="A clinician confirms frailty with the Clinical Frailty Scale when reviewing a ranked person.",
                       failure_consequence="Ranking rests on a superseded measure."),
                     R("R6", "No adopted diagnosis is awaiting terminology reassessment", 100, "reconciliations_current",
                       ["NHC-DE-0183", "NHC-DE-0187"], criticality="mandatory", services=["NHC-DEP-01"],
                       rationale="A diagnosis whose mapping changed after adoption may be in the wrong condition group.",
                       failure_consequence="Risk includes classifications derived under superseded terminology.")]),
    DecisionContext("NHC-DC-02", "Care plan coverage measure", "Quarterly assurance against the 95% ambition",
                    "Counts people with complex needs who have an agreed personalised care and support plan. Being able to "
                    "calculate the indicator is distinct from the quality of the plans it counts.",
                    LOCAL, ["NHC-DE-0023", "NHC-DE-0081", "NHC-DE-0083", "NHC-DE-0084", "NHC-DE-0080"], [],
                    [R("R1", "Complex-needs status can be derived for everyone on the caseload", 100, "complex_derivable",
                       ["NHC-DE-0023"], criticality="mandatory", services=["NHC-DEP-01"],
                       rationale="The denominator of the indicator.", failure_consequence="The indicator cannot be calculated."),
                     R("R2", "Agreed plans have a review date", 95, "review_date_present", ["NHC-DE-0084"], criticality="mandatory",
                       services=["NHC-DEP-01"]),
                     R("R3", "Agreed plans record what matters to the person", 100, "what_matters_present", ["NHC-DE-0080"],
                       criticality="mandatory", services=["NHC-DEP-01"]),
                     R("R4", "Agreed plans are visible to the person and other services through the SPR", 95,
                       "agreed_published", ["NHC-DE-0088"], criticality="desirable", services=["NHC-DEP-01"],
                       failure_consequence="The plan is counted but others cannot see it.")]),
    DecisionContext("NHC-DC-03", "MDT case review", "Weekly integrated neighbourhood team MDT",
                    "Selects people for discussion, records decisions and assigns responsibility for actions.", LOCAL,
                    ["NHC-DE-0022", "NHC-DE-0021", "NHC-DE-0081", "NHC-DE-0080", "NHC-DE-0132"],
                    ["NHC-DE-0134", "NHC-DE-0110"],
                    [R("R1", "Discussed cases have a recorded outcome", 100, "mdt_outcome_present", ["NHC-DE-0134"],
                       criticality="mandatory", services=["NHC-DEP-01"]),
                     R("R2", "People with complex needs have a named lead professional", 95, "lead_professional_present",
                       ["NHC-DE-0020"], criticality="mandatory", services=["NHC-DEP-01"]),
                     R("R3", "Actions agreed at the MDT are assigned to a team", 100, "mdt_actions_assigned", ["NHC-DE-0110"],
                       criticality="mandatory", services=["NHC-DEP-01"], scope=PROC)]),
    DecisionContext("NHC-DC-04", "Record access decision", "Every opening of a person's record, locally and in the SPR",
                    "Decides whether a practitioner may see a record, and how much of it. Identity, relationship, policy "
                    "and evidence currency are assessed independently.", LOCAL,
                    ["NHC-DE-0001", "NHC-DE-0019", "NHC-DE-0075", "NHC-DE-0104", "NHC-DE-0010"],
                    ["NHC-DE-0140", "NHC-DE-0141"],
                    [R("R1", "Sharing consent is recorded for everyone", 100, "consent_recorded", ["NHC-DE-0019"],
                       criticality="mandatory", services=["NHC-DEP-01"]),
                     R("R2", "NHS numbers pass the Modulus 11 check", 100, "nhs_valid", ["NHC-DE-0001"], criticality="mandatory",
                       bindings=["NHC-BND-0001"], services=["NHC-DEP-01"]),
                     R("R3", "Every SPR request asserts a legitimate relationship", None, "", ["NHC-DE-0140"],
                       method="evidence-based", criticality="mandatory", services=["NHC-DEP-11"], max_evidence_age_days=90,
                       evidence="SPR access log and refusal test"),
                     R("R4", "The person's identity has been verified against the national demographic service", None, "",
                       ["NHC-DE-0001"], method="qualitative", criticality="mandatory", services=["NHC-DEP-12"],
                       failure_consequence="A record could be opened for the wrong person.")]),
    DecisionContext("NHC-DC-05", "Reconciliation of hospital diagnoses", "Opening a record that the SPR has enriched",
                    "Decides whether a diagnosis found in the SPR should change the person's neighbourhood cohort and risk. "
                    "Assured at three levels: the caseload's data, each individual diagnosis (under policy "
                    "NHC-DC-05-instance, enforced in the application), and the process the application followed.",
                    LOCAL, ["NHC-DE-0030", "NHC-DE-0031", "NHC-DE-0032", "NHC-DE-0150", "NHC-DE-0151"],
                    ["NHC-DE-0030", "NHC-DE-0181", "NHC-DE-0186"],
                    [R("R1", "SPR conditions carry a native national code or an equivalent translation", 95,
                       "spr_national_code", ["NHC-DE-0030", "NHC-DE-0031", "NHC-DE-0032"], criticality="conditional",
                       bindings=["NHC-BND-0048", "NHC-BND-0199", "NHC-BND-0052", "NHC-BND-0054"],
                       services=["NHC-DEP-02", "NHC-DEP-04", "NHC-DEP-05"],
                       mitigation="Approximate and local codes are reviewed individually under the instance policy "
                                  "before any adoption.",
                       rationale="Approximate translations and local codes cannot be interpreted reliably at scale."),
                     R("R2", "Hospital diagnoses have a completed duplicate assessment that found no duplicate", 98,
                       "spr_duplicate_assessed_free", ["NHC-DE-0150"], criticality="mandatory",
                       services=["NHC-DEP-02", "NHC-DEP-06"],
                       rationale="Unassessed diagnoses are counted separately: the absence of a duplicate flag is not "
                                 "evidence that the assessment succeeded.",
                       failure_consequence="Conditions may be double counted in cohorts and risk."),
                     R("R3", "Mappings in use come from the assessed concept map versions and have supported assurance",
                       None, "mapping_assured", ["NHC-DE-0031", "NHC-DE-0032"], method="evidence-based",
                       criticality="mandatory", bindings=["NHC-BND-0052", "NHC-BND-0054"],
                       services=["NHC-DEP-04", "NHC-DEP-05"], evidence="Supported mapping verification for the version in use",
                       max_evidence_age_days=365),
                     R("R4", "Every diagnosis adopted into the neighbourhood record was supported under the policy in force",
                       100, "adoptions_conform", ["NHC-DE-0186", "NHC-DE-0187"], criticality="mandatory", scope=PROC,
                       services=["NHC-DEP-01"], rationale="Independent assurance that enforcement matched the policy."),
                     R("R5", "The policy enforced by the application is the version registered here", None, "policy_consistent",
                       [], method="evidence-based", criticality="mandatory", scope=PROC, services=["NHC-DEP-01"])]),
    DecisionContext("NHC-DC-06", "Referral triage at the single point of access", "Receipt of a referral",
                    "Decides who should respond to a referral and how quickly. Information needed for triage is distinct "
                    "from what establishes acceptance and responsibility.", LOCAL,
                    ["NHC-DE-0001", "NHC-DE-0100", "NHC-DE-0102", "NHC-DE-0103", "NHC-DE-0104"], ["NHC-DE-0101"],
                    [R("R1", "Referrals state a reason", 100, "referral_reason_present", ["NHC-DE-0102"], criticality="mandatory",
                       services=["NHC-DEP-01"]),
                     R("R2", "Urgency survives exchange without loss", None, "", ["NHC-DE-0100"], method="qualitative",
                       criticality="conditional", bindings=["NHC-BND-0137", "NHC-BND-0139"], max_evidence_age_days=180,
                       mitigation="Telephone the receiving team for any referral marked Urgent or Soon."),
                     R("R3", "Accepted referrals add the receiving team to the care team", 100, "referral_acceptance_recorded",
                       ["NHC-DE-0101"], criticality="mandatory", scope=PROC, services=["NHC-DEP-01"],
                       rationale="Acceptance must establish responsibility, not just change a status.")]),
    DecisionContext("NHC-DC-07", "End of life care co-ordination", "Out-of-hours or urgent response to a person near the end of life",
                    "Lets any responder act on the person's wishes about treatment and place of death. Human-readable "
                    "availability is distinct from machine-actionable status.", LOCAL,
                    ["NHC-DE-0014", "NHC-DE-0085", "NHC-DE-0086", "NHC-DE-0087"], [],
                    [R("R1", "People approaching end of life have a recorded preferred place of death", 80,
                       "preferred_place_present", ["NHC-DE-0087"], criticality="mandatory", services=["NHC-DEP-01"]),
                     R("R2", "ReSPECT status is machine-actionable by receiving services", 95, "respect_structured",
                       ["NHC-DE-0086"], criticality="mandatory", bindings=["NHC-BND-0115", "NHC-BND-0116"],
                       services=["NHC-DEP-01"], rationale="Assessed from the registered representation, not by searching text.",
                       failure_consequence="Out-of-hours systems cannot act on the person's recommendations automatically."),
                     R("R3", "ReSPECT status and wishes are readable by a person in the published plan", 95, "respect_readable",
                       ["NHC-DE-0086", "NHC-DE-0087"], criticality="desirable", services=["NHC-DEP-01"])]),
    DecisionContext("NHC-DC-08", "Medicines and results review", "Structured medication review; frailty review",
                    "Uses SPR medicines and pathology to inform medication reviews and deterioration checks.", LOCAL,
                    ["NHC-DE-0040", "NHC-DE-0043", "NHC-DE-0044"], [],
                    [R("R1", "Medicines are coded in dm+d", 95, "medicines_coded", ["NHC-DE-0040"], criticality="mandatory",
                       services=["NHC-DEP-02"]),
                     R("R2", "Result units are coded in UCUM", 95, "units_coded", ["NHC-DE-0044"], criticality="mandatory",
                       services=["NHC-DEP-02"]),
                     R("R3", "Test codes have valid LOINC syntax", 100, "loinc_valid", ["NHC-DE-0043"], criticality="desirable",
                       services=["NHC-DEP-02"]),
                     R("R4", "Test codes are members of the LOINC release in use", 100, "loinc_member", ["NHC-DE-0043"],
                       criticality="mandatory", services=["NHC-DEP-02", "NHC-DEP-08"]),
                     R("R5", "Results carry their source", 100, "results_provenance", ["NHC-DE-0151"], criticality="desirable",
                       services=["NHC-DEP-02"])]),
    DecisionContext("NHC-DC-09", "Responding to hospital admission and discharge", "Receipt of an event notification",
                    "Turns a notification that a person on the caseload has been admitted or discharged into action by "
                    "their lead professional. Delivery, assignment, acknowledgement and completion are assessed separately.",
                    LOCAL, ["NHC-DE-0171", "NHC-DE-0001", "NHC-DE-0172", "NHC-DE-0010"],
                    ["NHC-DE-0110", "NHC-DE-0132", "NHC-DE-0018"],
                    [R("R1", "Published events about people on the caseload were delivered to the application", 100,
                       "events_delivered", ["NHC-DE-0170"], criticality="mandatory", services=["NHC-DEP-09", "NHC-DEP-10"]),
                     R("R2", "Events identify the person by a valid NHS number", 100, "events_nhs_valid", ["NHC-DE-0001"],
                       criticality="mandatory", bindings=["NHC-BND-0005", "NHC-BND-0006"], services=["NHC-DEP-01"]),
                     R("R3", "A task is assigned for every event about a person on the caseload", 100, "events_assigned",
                       ["NHC-DE-0175", "NHC-DE-0192"], criticality="mandatory", services=["NHC-DEP-01"]),
                     R("R4", "Assigned tasks are acknowledged within one day", 100, "events_acknowledged",
                       ["NHC-DE-0189"], criticality="conditional", services=["NHC-DEP-01"],
                       mitigation="Unacknowledged events are escalated and reviewed at the next MDT."),
                     R("R5", "Completed tasks record what was done", 100, "events_completed", ["NHC-DE-0190", "NHC-DE-0191"],
                       criticality="desirable", services=["NHC-DEP-01"],
                       rationale="A status change alone is not evidence that the event's purpose was met."),
                     R("R6", "Notification latency (received minus occurred) is within one day", 100, "events_latency",
                       ["NHC-DE-0172", "NHC-DE-0177"], criticality="mandatory", services=["NHC-DEP-01", "NHC-DEP-10"])]),
]

# --------------------------------------------------------------------------- authored issues

ISSUES = [
    Issue("NHC-IS-01", "Superseded frailty measure still drives the risk score", ["NHC-DE-0015", "NHC-DE-0016", "NHC-DE-0022"],
          "Superseded in use",
          "The neighbourhood application records and scores on the original eFI category, which the registry records as superseded by eFI2.",
          "Implement NHC-DE-0016 from the GP record via the SPR, confirm eFI2 thresholds, and re-register NHC-DE-0022 as a new version."),
    Issue("NHC-IS-02", "Sex exported as administrative gender", ["NHC-DE-0005", "NHC-DE-0006"], "Semantic gap",
          "A locally recorded sex is written to FHIR Patient.gender, which means administrative gender. Receivers cannot tell which concept they hold.",
          "Agree which concept the neighbourhood needs, and use the national representation for it."),
    Issue("NHC-IS-03", "Organisations identified by name, not ODS code", ["NHC-DE-0010", "NHC-DE-0063"], "Missing national code",
          "Registered practice and team organisation are held and exchanged as display names. Event subscriptions "
          "therefore filter on a practice name, which breaks silently if the name changes.",
          "Bind both to ODS organisation codes."),
    Issue("NHC-IS-04", "End of life wishes flattened into narrative", ["NHC-DE-0085", "NHC-DE-0086", "NHC-DE-0087"],
          "Lossy translation",
          "Advance care plan, ReSPECT and preferred place of death are structured locally but published to the SPR as note text, so no receiving service can act on them automatically.",
          "Model them as structured elements in the published CarePlan, aligned to national ReSPECT and end of life standards."),
    Issue("NHC-IS-05", "Referral states collapse in exchange", ["NHC-DE-0101", "NHC-DE-0100"], "Lossy translation",
          "Pending and Accepted both become FHIR 'active', and 'Soon' has no FHIR equivalent.",
          "Carry business status in ServiceRequest with an agreed extension or a Task, and agree a national urgency value set."),
    Issue("NHC-IS-06", "Review date carried in plan period end", ["NHC-DE-0084", "NHC-DE-0083"], "Semantic gap",
          "CarePlan.period.end means the plan stops applying; the application uses it for the review date.",
          "Carry the review date in a dedicated element or extension."),
    Issue("NHC-IS-07", "Local hospital codes reach the national record", ["NHC-DE-0032", "NHC-DE-0150"], "Local variation",
          "Riverside General sends diagnoses coded in a local scheme with no national meaning. The terminology service "
          "maps one of the three codes to SNOMED CT; the other two can only be flagged.",
          "Agree national concepts for the remaining codes and map at source; register the local scheme until it is retired."),
    Issue("NHC-IS-08", "ICD-10 to SNOMED CT translation is not equivalence", ["NHC-DE-0031", "NHC-DE-0030"], "Semantic gap",
          "Several ICD-10 codes map to SNOMED CT concepts that are broader or narrower, producing probable duplicates and shifted meaning.",
          "Use the published national map with its equivalence attributes, and de-duplicate using SNOMED CT subsumption."),
    Issue("NHC-IS-09", "Medicines and units not coded", ["NHC-DE-0040", "NHC-DE-0044"], "Missing national code",
          "Medicines arrive as text without dm+d codes and result units without UCUM codes.",
          "Require dm+d and UCUM coding from source systems feeding the SPR."),
    Issue("NHC-IS-10", "Admission count recorded instead of derived", ["NHC-DE-0018", "NHC-DE-0048"], "Semantic gap",
          "The neighbourhood records its own count of admissions, which can drift from the hospital record in the SPR.",
          "Derive the count from SPR hospital admissions at the point of use."),
    Issue("NHC-IS-11", "Job roles and access tiers are local", ["NHC-DE-0066", "NHC-DE-0141"], "Local variation",
          "Practitioner roles are free text and SPR tiers are inferred from team type.",
          "Use national RBAC job role codes from CIS2 to derive access tiers."),
]
