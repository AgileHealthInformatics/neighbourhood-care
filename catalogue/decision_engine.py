"""Non-compensatory decision assurance.

A decision is assessed from the outcomes of its individual requirements and their
criticality in that decision context. Passing requirements never compensate for a
failed mandatory one, and evidence that is unknown, stale or unavailable is never
treated as passing.

This module is pure (no I/O) so that the same rules can be evaluated by the catalogue
(independent assurance) and enforced locally by an application from a versioned policy
(policy enforcement), without the application calling the catalogue at run time.

A status of "Supported" means supported against the registered demonstration
requirements. It is not a clinical safety assessment.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

# Requirement assessment outcomes
PASS, FAIL, UNKNOWN, NOT_ASSESSED, NOT_APPLICABLE, STALE, UNAVAILABLE, ERROR = (
    "PASS", "FAIL", "UNKNOWN", "NOT ASSESSED", "NOT APPLICABLE", "STALE", "UNAVAILABLE", "ASSESSMENT ERROR")
OUTCOMES = {
    PASS: "Available evidence satisfies the requirement",
    FAIL: "Available evidence demonstrates that the requirement is not satisfied",
    UNKNOWN: "Evidence is insufficient to determine the result",
    NOT_ASSESSED: "No assessment has been performed",
    NOT_APPLICABLE: "The requirement does not apply: there are no applicable records or instances",
    STALE: "Previously available evidence is no longer sufficiently current",
    UNAVAILABLE: "Assessment cannot be completed because a dependency is unavailable",
    ERROR: "The assessment itself failed to run",
}
INDETERMINATE = {UNKNOWN, NOT_ASSESSED, STALE, UNAVAILABLE, ERROR}

# Criticality, always relative to a decision context
MANDATORY, CONDITIONAL, DESIRABLE = "mandatory", "conditional", "desirable"
CRITICALITY = {
    MANDATORY: "Failure prevents the decision being supported through the intended process. Nothing compensates.",
    CONDITIONAL: "Failure restricts use. A defined, applicable alternative procedure may let a decision continue.",
    DESIRABLE: "Failure reduces utility, efficiency or confidence but does not prevent the decision.",
}

# Decision-level statuses
SUPPORTED, CONDITIONALLY, UNSUPPORTED, NOT_ASSURED, D_NOT_APPLICABLE = (
    "Supported", "Conditionally supported", "Unsupported", "Not assured", "Not applicable")
DECISION_STATUSES = {
    SUPPORTED: "All applicable mandatory and conditional requirements are satisfied",
    CONDITIONALLY: "Mandatory requirements are satisfied and an authorised alternative applies",
    UNSUPPORTED: "At least one mandatory requirement has failed, or a conditional one has failed with no alternative",
    NOT_ASSURED: "Mandatory evidence is missing, stale or unavailable",
    D_NOT_APPLICABLE: "The decision does not apply to the assessed population or instance",
}
SAFETY_NOTE = ("Supported means supported against the registered demonstration requirements. "
               "It is not a clinical safety assessment.")


@dataclass
class Assessed:
    """One requirement's outcome, ready for the decision rule."""
    id: str
    criticality: str
    outcome: str
    text: str = ""
    mitigation: str = ""
    detail: str = ""


@dataclass
class Decision:
    status: str
    explanation: str
    blocking: list[Assessed] = field(default_factory=list)
    restrictions: list[str] = field(default_factory=list)
    limitations: list[Assessed] = field(default_factory=list)


def compare(value: float, threshold: float, comparator: str = "min") -> bool:
    """Compare an unrounded measurement with its threshold. Rounding is for presentation only."""
    if comparator == "min":
        return value >= threshold
    if comparator == "max":
        return value <= threshold
    if comparator == "exact":
        return value == threshold
    raise ValueError(f"Unknown comparator {comparator}")


def quantitative(passes: int, total: int, threshold: float, comparator: str = "min", unknown: int = 0,
                 cause: str = UNKNOWN) -> str:
    """Outcome of a percentage requirement where some instances could not be assessed.

    Unknown instances are counted neither as passes nor as failures: the result is PASS only if it holds
    whatever the unknown instances turn out to be, FAIL only if it fails whatever they turn out to be, and
    otherwise indeterminate (cause: UNKNOWN or UNAVAILABLE)."""
    if total == 0:
        return NOT_APPLICABLE
    best, worst = 100 * (passes + unknown) / total, 100 * passes / total
    if comparator == "max":
        best, worst = worst, best
    ok_best, ok_worst = compare(best, threshold, comparator), compare(worst, threshold, comparator)
    if ok_worst:
        return PASS
    if not ok_best:
        return FAIL
    return cause


def decide(items: list[Assessed]) -> Decision:
    applicable = [i for i in items if i.outcome != NOT_APPLICABLE]
    mandatory = [i for i in applicable if i.criticality == MANDATORY]
    conditional = [i for i in applicable if i.criticality == CONDITIONAL]
    desirable = [i for i in applicable if i.criticality == DESIRABLE]
    limits = [i for i in desirable if i.outcome != PASS]
    if not mandatory and not conditional:
        if not applicable:
            return Decision(D_NOT_APPLICABLE, "No requirement applies to the assessed population or instance.")
    failed = [i for i in mandatory if i.outcome == FAIL]
    if failed:
        return Decision(UNSUPPORTED, "At least one mandatory requirement has failed. Other passing requirements "
                                     "cannot compensate.", blocking=failed, limitations=limits)
    unknown = [i for i in mandatory if i.outcome in INDETERMINATE]
    if unknown:
        return Decision(NOT_ASSURED, "Mandatory evidence is missing, stale or unavailable, so the decision cannot be "
                                     "assured either way.", blocking=unknown, limitations=limits)
    cond_bad = [i for i in conditional if i.outcome != PASS]
    no_alt = [i for i in cond_bad if not i.mitigation]
    if no_alt:
        hard = [i for i in no_alt if i.outcome == FAIL]
        if hard:
            return Decision(UNSUPPORTED, "A conditional requirement has failed and no authorised alternative is "
                                         "defined.", blocking=hard, limitations=limits)
        return Decision(NOT_ASSURED, "A conditional requirement could not be assessed and no authorised alternative "
                                     "is defined.", blocking=no_alt, limitations=limits)
    if cond_bad:
        return Decision(CONDITIONALLY, "Mandatory requirements are satisfied. Conditional requirements are not, so the "
                                       "decision may continue only through the authorised alternative.",
                        blocking=cond_bad, restrictions=[i.mitigation for i in cond_bad], limitations=limits)
    return Decision(SUPPORTED, "All applicable mandatory and conditional requirements are satisfied."
                    + (" Desirable requirements not met reduce confidence or efficiency." if limits else ""),
                    limitations=limits)


def outcome_for_terminology(status: str) -> str:
    """Map a terminology operation status to a requirement outcome."""
    return {"SUCCESS": PASS, "STALE_CACHE": STALE, "VERSION_MISMATCH": STALE, "UNSUPPORTED": UNKNOWN}.get(status, UNAVAILABLE)


def css(status_or_outcome: Optional[str]) -> str:
    """Stable CSS class name for a status or outcome."""
    return (status_or_outcome or "none").lower().replace(" ", "-")
