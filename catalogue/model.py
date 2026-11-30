"""Metamodel for the metadata catalogue, following ISO/IEC 11179.

Meaning is separated from representation and from implementation:

* an Object class (for example Person) and a property (for example frailty status)
  form a Data element concept, which is meaning only;
* a Value domain says how a value is represented (datatype, format, permissible
  values or code system);
* a Data element pairs one concept with one value domain, so several data elements
  can represent the same concept differently (eFI category, eFI2 score and Clinical
  Frailty Scale all represent "Person: frailty status");
* a Binding records where a data element is implemented (a database column, a FHIR
  path, a request header or a derivation) and with what fidelity;
* a Value map records how values in one domain correspond to another, with explicit
  equivalence;
* a Decision context links data elements to the care decision that relies on them,
  with fitness-for-purpose requirements that the catalogue measures.

Every registered item carries a layer (national core, regional, neighbourhood
extension), a steward, a registration status and a history.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

LAYERS = ["National core", "Regional (ICS)", "Neighbourhood extension"]
STATUSES = ["Candidate", "Recorded", "Qualified", "Standard", "Superseded", "Retired"]
FIDELITY = {
    "unassessed": "No semantic assessment has been made. No claim of fidelity is implied.",
    "exact": "Implemented with the registered meaning and value domain.",
    "mapped": "Values translated through a registered value map without loss of meaning.",
    "approximate": "Implemented in a target whose meaning differs from the registered concept.",
    "lossy": "Translation collapses distinctions the registered concept makes.",
    "text": "Carried only as narrative text; not computable by a receiver.",
}
EQUIVALENCE = ["equivalent", "wider", "narrower", "approximate", "no equivalent"]


@dataclass
class ObjectClass:
    id: str
    name: str
    definition: str


@dataclass
class DataElementConcept:
    id: str
    name: str
    object_class: str
    property: str
    definition: str


@dataclass
class ValueDomain:
    id: str
    name: str
    datatype: str
    representation: str
    definition: str
    permissible: list[tuple[str, str]] = field(default_factory=list)  # (value, meaning)
    code_system: str = ""
    check: str = ""  # nhs, sctid, loinc, icd10, postcode, date, datetime, int, decimal, bool
    layer: str = "Neighbourhood extension"
    steward: str = ""
    status: str = "Qualified"
    reference: str = ""

    @property
    def enumerated(self) -> bool:
        return bool(self.permissible)


@dataclass
class Binding:
    """Where a data element is implemented, and the fidelity its author declares.

    The declared fidelity is a claim, not an assurance: it defaults to "unassessed", never to "exact". Whether the
    claim is supported, and who has scrutinised that evidence, are recorded separately in AssuranceAssessments
    that reference the binding by its stable identifier."""
    impl: str
    path: str
    fidelity: str = "unassessed"
    obligation: str = "Optional"
    note: str = ""
    vd: Optional[str] = None  # value domain to check against; None = element's own, "" = do not check
    value_map: str = ""
    id: str = ""  # stable identifier, NHC-BND-nnnn; unchanged when descriptive attributes change
    version: str = "1"
    rationale: str = ""


@dataclass
class HistoryEvent:
    date: str
    status: str
    note: str


@dataclass
class DataElement:
    id: str
    name: str
    dec: str  # DataElementConcept id
    vd: str
    definition: str
    layer: str
    status: str
    steward: str
    version: str = "1"
    guide: str = ""
    reference: str = ""
    derivation: str = ""
    derived_from: list[str] = field(default_factory=list)
    superseded_by: str = ""
    supersedes: str = ""
    sensitivity: str = "Personal"
    bindings: list[Binding] = field(default_factory=list)
    history: list[HistoryEvent] = field(default_factory=list)


@dataclass
class ValueMapRow:
    source: str
    target: str
    equivalence: str
    note: str = ""


@dataclass
class ValueMap:
    id: str
    name: str
    source_vd: str
    target_vd: str
    rows: list[ValueMapRow]
    steward: str
    note: str = ""


CRITICALITIES = ["mandatory", "conditional", "desirable"]
METHODS = ["quantitative", "qualitative", "evidence-based", "composite"]
SCOPES = ["Individual decision instance", "Caseload or population", "Process", "Organisation"]


@dataclass
class Requirement:
    """A fitness-for-purpose requirement, always relative to one decision context.

    Its criticality says what failure means for that decision: the same data characteristic can be mandatory in one
    context and desirable in another."""
    id: str
    text: str
    threshold: Optional[float]  # percentage, or None for qualitative
    measure: str = ""  # key into checks.MEASURES
    elements: list[str] = field(default_factory=list)
    criticality: str = "mandatory"
    rationale: str = ""
    method: str = "quantitative"
    comparator: str = "min"
    bindings: list[str] = field(default_factory=list)  # NHC-BND ids
    services: list[str] = field(default_factory=list)  # NHC-DEP ids
    evidence: str = ""  # minimum assurance evidence
    max_evidence_age_days: Optional[int] = None
    failure_consequence: str = ""
    mitigation: str = ""  # authorised alternative procedure; required for conditional operation
    scope: str = "Caseload or population"
    owner: str = ""
    version: str = "2"


@dataclass
class DecisionContext:
    id: str
    name: str
    decision_point: str
    description: str
    owner: str
    inputs: list[str]
    outputs: list[str]
    requirements: list[Requirement]


@dataclass
class Implementation:
    id: str
    name: str
    kind: str
    system: str
    description: str


@dataclass
class Issue:
    id: str
    title: str
    elements: list[str]
    kind: str  # Semantic gap, Lossy translation, Superseded in use, Missing national code, Local variation
    description: str
    recommendation: str


# --------------------------------------------------------------------------- semantic assurance

VERIFICATION = {
    "supported": "The available evidence supports the declared fidelity.",
    "contradicted": "The available evidence contradicts the declared fidelity.",
    "inconclusive": "The evidence examined does not settle the claim.",
    "not tested": "No verification has been carried out.",
}
REVIEW = {
    "unreviewed": "No one other than the assessor has examined the evidence.",
    "self-reviewed": "Reviewed by the person who made the assessment.",
    "peer-reviewed": "Reviewed by another participant in the same team or programme.",
    "independently reviewed": "Challenged by someone outside the programme who is not the author of the claim.",
}
ASSURANCE_ROLES = {
    "metadata steward": "Registers bindings and declares their fidelity.",
    "implementation owner": "Owns the system that implements the binding.",
    "semantic verifier": "Tests whether the declared fidelity is supported.",
    "domain reviewer": "Scrutinises the interpretation from a clinical or care perspective.",
    "assurance approver": "Accepts or rejects an assessment once reviewed.",
}
EVIDENCE_TYPES = {
    "schema inspection": ("A field or implementation path exists", "Preservation of clinical meaning"),
    "value-domain validation": ("Values conform to permitted representations", "Accuracy of the recorded observation"),
    "FHIR profile validation": ("A resource conforms to specified structural constraints",
                                "Equivalence of source and target concepts"),
    "definition comparison": ("Source and target definitions have been examined", "Correctness of run-time transformation"),
    "mapping verification": ("A specified mapping behaves as expected", "Universal appropriateness of the mapping"),
    "round-trip testing": ("Information survives a particular transformation sequence", "Correctness of the originating data"),
    "negative testing": ("Known semantic defects are detected", "Absence of all possible defects"),
    "clinical or domain review": ("Interpretation has been scrutinised by a suitably qualified person",
                                  "Correctness of every implementation instance"),
    "independent review": ("Evidence has been challenged by someone other than its author", "Absolute certainty"),
}


@dataclass
class AssuranceParticipant:
    id: str
    name: str
    role: str
    organisation: str
    simulated: bool = True  # synthetic users exercising roles; never genuine independent assurance
    external: bool = False


@dataclass
class Evidence:
    id: str
    type: str  # key into EVIDENCE_TYPES
    title: str
    summary: str
    produced_by: str  # participant id or "automated:<check>"
    produced_on: str
    reference: str = ""  # test, document, page or API path
    automated: bool = False
    result: str = ""  # pass, fail, observation


@dataclass
class AssuranceAssessment:
    """An assessment of one binding's declared fidelity. A binding can have several, by different methods and
    assessors; none overwrites the declared claim."""
    id: str
    binding: str  # NHC-BND id
    binding_version: str
    claimed_fidelity: str
    method: str
    outcome: str  # key into VERIFICATION
    evidence: list[str]
    assessor: str  # participant id or automated process
    assessor_role: str
    assessed_on: str
    applicability: str
    limitations: str
    review_status: str = "unreviewed"
    review_date: str = ""
    validity_conditions: list[str] = field(default_factory=list)
    finding: str = ""  # what the assessment concluded, in words


@dataclass
class Review:
    id: str
    assessment: str
    reviewer: str  # participant id
    role: str
    decision: str  # accept, challenge, reject
    comment: str
    date: str


@dataclass
class ServiceDependency:
    """A decision requirement's dependency on a technical operation and the artefacts it needs."""
    id: str
    service: str  # SPR, TERM, EVENTS, DB
    operation: str
    artefact: str
    version_policy: str
    strength: str  # mandatory, conditional, desirable
    alternative: str
    cache_policy: str
    failure_consequence: str
    recovery: str
    owner: str
