"""Domain services: cohorts, risk stratification, access control and audit."""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m

# High-priority cohorts and long-term condition groups named in the
# Neighbourhood Health Framework (March 2026), Goal 1.
PRIORITY_CONDITION_GROUPS = ["CVD", "Diabetes", "COPD", "Dementia", "Mental health"]
COHORTS = ["Frailty", "End of life", "Care home", "Housebound", "Multiple LTCs"]
TIERS = ["Very high", "High", "Moderate", "Low"]
EFI_WEIGHT = {"Fit": 0, "Mild": 1, "Moderate": 2, "Severe": 3}
CARE_PLAN_TARGET = 95  # per cent of people with complex needs with an agreed plan by 2027


# --------------------------------------------------------------------------- NHS number

def nhs_check_digit(nine: str) -> Optional[int]:
    """Modulus 11 check digit. Returns None when the stem is invalid (check would be 10)."""
    total = sum(int(d) * (10 - i) for i, d in enumerate(nine))
    check = 11 - (total % 11)
    if check == 11:
        return 0
    if check == 10:
        return None
    return check


def is_valid_nhs_number(value: str) -> bool:
    digits = value.replace(" ", "")
    if len(digits) != 10 or not digits.isdigit():
        return False
    return nhs_check_digit(digits[:9]) == int(digits[9])


def synthetic_nhs_number(rng: random.Random, used: set[str]) -> str:
    """Generate a valid NHS number in the 999 test range (never issued to real people)."""
    while True:
        stem = "999" + "".join(str(rng.randint(0, 9)) for _ in range(6))
        check = nhs_check_digit(stem)
        if check is None:
            continue
        number = stem + str(check)
        if number not in used:
            used.add(number)
            return number


def format_nhs(value: str) -> str:
    v = (value or "").replace(" ", "")
    return f"{v[:3]} {v[3:6]} {v[6:]}" if len(v) == 10 else value


# --------------------------------------------------------------------------- cohorts & risk

def age(dob: date, today: Optional[date] = None) -> int:
    today = today or date.today()
    return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))


def cohorts(p: m.Patient) -> list[str]:
    out = []
    if p.efi_category in ("Moderate", "Severe"):
        out.append("Frailty")
    if p.end_of_life:
        out.append("End of life")
    if p.care_home:
        out.append("Care home")
    if p.housebound:
        out.append("Housebound")
    if len(p.conditions) >= 2:
        out.append("Multiple LTCs")
    return out


def condition_groups(p: m.Patient) -> list[str]:
    return sorted({c.category for c in p.conditions if c.category in PRIORITY_CONDITION_GROUPS})


@dataclass
class Risk:
    score: int
    tier: str
    reasons: list[str] = field(default_factory=list)

    @property
    def css(self) -> str:
        return {"Very high": "vhigh", "High": "high", "Moderate": "mod", "Low": "low"}[self.tier]


def risk(p: m.Patient) -> Risk:
    """Transparent additive score. Illustrative only: a real deployment would use a
    validated, locally calibrated risk stratification tool."""
    score, reasons = 0, []
    w = EFI_WEIGHT.get(p.efi_category, 0)
    if w:
        score += w
        reasons.append(f"eFI {p.efi_category.lower()} frailty (+{w})")
    groups = condition_groups(p)
    if groups:
        g = min(len(groups), 3)
        score += g
        reasons.append(f"{len(groups)} priority LTC group(s): {', '.join(groups)} (+{g})")
    if p.end_of_life:
        score += 3
        reasons.append("Identified as approaching end of life (+3)")
    if p.care_home:
        score += 2
        reasons.append("Care home resident (+2)")
    elif p.housebound:
        score += 1
        reasons.append("Housebound (+1)")
    if p.nel_admissions_12m:
        a = min(p.nel_admissions_12m, 3)
        score += a
        reasons.append(f"{p.nel_admissions_12m} non-elective admission(s) in 12 months (+{a})")
    if p.living_situation == "Lives alone":
        score += 1
        reasons.append("Lives alone (+1)")
    tier = "Very high" if score >= 8 else "High" if score >= 5 else "Moderate" if score >= 2 else "Low"
    return Risk(score, tier, reasons)


def is_complex(p: m.Patient) -> bool:
    """People with complex needs, for the 95% agreed care plan ambition."""
    if risk(p).tier in ("Very high", "High"):
        return True
    return any(c in cohorts(p) for c in ("Frailty", "End of life", "Care home", "Housebound"))


def care_plan_state(p: m.Patient) -> str:
    cp = p.care_plan
    if not cp:
        return "None"
    if cp.status == "Agreed" and cp.review_date and cp.review_date < date.today():
        return "Review overdue"
    return cp.status


# --------------------------------------------------------------------------- access control

def access_basis(db: Session, user: m.Practitioner, p: m.Patient) -> Optional[str]:
    """Return the legitimate relationship that permits this user to view the record,
    or None when the record is restricted for them."""
    if p.registered_practice_id == user.team_id:
        return "Registered GP practice"
    for inv in p.involvements:
        if inv.team_id == user.team_id and inv.status == "Active":
            return "Active member of the care team"
    for r in p.referrals:
        if r.to_team_id == user.team_id and r.status == "Pending":
            return "Pending referral to your team"
    if p.consent_to_share and user.team.neighbourhood_id == p.neighbourhood_id:
        return "Consent to share across the neighbourhood team"
    grant = db.scalar(
        select(m.AccessGrant)
        .where(m.AccessGrant.practitioner_id == user.id, m.AccessGrant.patient_id == p.id,
               m.AccessGrant.expires_at > datetime.now())
        .order_by(m.AccessGrant.expires_at.desc())
    )
    if grant:
        return f"Break-glass access until {grant.expires_at:%H:%M}"
    return None


def audit(db: Session, user: Optional[m.Practitioner], action: str,
          patient: Optional[m.Patient] = None, detail: str = "", break_glass: bool = False) -> None:
    db.add(m.AuditEvent(
        practitioner_id=user.id if user else None,
        patient_id=patient.id if patient else None,
        action=action, detail=detail, break_glass=break_glass,
    ))


def assessment_currency(p, recs=None, unrecorded: int = 0) -> dict:
    """How current the person's terminology-dependent assessment (cohorts, condition groups, risk) is.

    The risk score uses locally stored categories, so it can always be calculated. What changes is whether it can be
    relied on: hospital diagnoses waiting for reconciliation may be missing from it, and a terminology release change
    may have altered the meaning of a diagnosis it already includes."""
    recs = recs if recs is not None else []
    pending = [r for r in recs if r.status in ("Pending reconciliation", "Ready for review")]
    reassess = [r for r in recs if r.status == "Reassessment required"]
    if reassess:
        return {"state": "Reassessment required", "css": "bad",
                "detail": f"{len(reassess)} adopted diagnosis(es) were derived under a terminology release whose mapping "
                          "has since changed. Cohorts and risk include them and need review."}
    if pending or unrecorded:
        n = len(pending) + unrecorded
        return {"state": "Potentially incomplete", "css": "warn",
                "detail": f"{n} hospital diagnosis(es) found in the SPR are awaiting reconciliation and are not "
                          "included in the cohorts or risk score."}
    return {"state": "Current", "css": "ok", "detail": "No hospital diagnoses are awaiting reconciliation."}
