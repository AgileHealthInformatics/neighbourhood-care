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
    impl: str
    path: str
    fidelity: str = "exact"
    obligation: str = "Optional"
    note: str = ""
    vd: Optional[str] = None  # value domain to check against; None = element's own, "" = do not check
    value_map: str = ""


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


@dataclass
class Requirement:
    id: str
    text: str
    threshold: Optional[float]  # percentage, or None for qualitative
    measure: str = ""  # key into checks.MEASURES
    elements: list[str] = field(default_factory=list)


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
