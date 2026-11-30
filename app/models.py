"""Domain model for the neighbourhood care coordination proof of concept.

The Person (Patient) is the central entity. Care teams from different sectors
(general practice, community health, social care, mental health, VCSE,
community pharmacy) are linked to the person through team involvements, and
share a single personalised care and support plan, referrals, tasks, contacts
and multidisciplinary team (MDT) case reviews. Every access and change is
written to an audit trail.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def _now() -> datetime:
    return datetime.now().replace(microsecond=0)


class Neighbourhood(Base):
    __tablename__ = "neighbourhood"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    code: Mapped[str] = mapped_column(String(20))
    population: Mapped[int] = mapped_column(Integer, default=0)
    contract_model: Mapped[str] = mapped_column(String(80), default="")

    teams: Mapped[list["CareTeam"]] = relationship(back_populates="neighbourhood")


class CareTeam(Base):
    __tablename__ = "care_team"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    short_name: Mapped[str] = mapped_column(String(16))
    team_type: Mapped[str] = mapped_column(String(60))
    organisation: Mapped[str] = mapped_column(String(120))
    sector: Mapped[str] = mapped_column(String(40))
    neighbourhood_id: Mapped[int] = mapped_column(ForeignKey("neighbourhood.id"))

    neighbourhood: Mapped[Neighbourhood] = relationship(back_populates="teams")
    practitioners: Mapped[list["Practitioner"]] = relationship(back_populates="team")


class Practitioner(Base):
    __tablename__ = "practitioner"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(80))
    team_id: Mapped[int] = mapped_column(ForeignKey("care_team.id"))

    team: Mapped[CareTeam] = relationship(back_populates="practitioners")


class Patient(Base):
    __tablename__ = "patient"

    id: Mapped[int] = mapped_column(primary_key=True)
    nhs_number: Mapped[str] = mapped_column(String(10), unique=True, index=True)
    given_name: Mapped[str] = mapped_column(String(80))
    family_name: Mapped[str] = mapped_column(String(80))
    date_of_birth: Mapped[date] = mapped_column(Date)
    sex: Mapped[str] = mapped_column(String(10))
    address: Mapped[str] = mapped_column(String(200))
    postcode: Mapped[str] = mapped_column(String(10))
    phone: Mapped[str] = mapped_column(String(20), default="")
    neighbourhood_id: Mapped[int] = mapped_column(ForeignKey("neighbourhood.id"))
    registered_practice_id: Mapped[int] = mapped_column(ForeignKey("care_team.id"))
    lead_practitioner_id: Mapped[Optional[int]] = mapped_column(ForeignKey("practitioner.id"), nullable=True)
    living_situation: Mapped[str] = mapped_column(String(40), default="Lives with family")
    housebound: Mapped[bool] = mapped_column(Boolean, default=False)
    care_home: Mapped[bool] = mapped_column(Boolean, default=False)
    end_of_life: Mapped[bool] = mapped_column(Boolean, default=False)
    efi_category: Mapped[str] = mapped_column(String(10), default="Fit")
    cfs_score: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    nel_admissions_12m: Mapped[int] = mapped_column(Integer, default=0)
    consent_to_share: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    neighbourhood: Mapped[Neighbourhood] = relationship()
    registered_practice: Mapped[CareTeam] = relationship(foreign_keys=[registered_practice_id])
    lead_practitioner: Mapped[Optional[Practitioner]] = relationship(foreign_keys=[lead_practitioner_id])
    conditions: Mapped[list["Condition"]] = relationship(back_populates="patient", cascade="all, delete-orphan")
    involvements: Mapped[list["TeamInvolvement"]] = relationship(back_populates="patient", cascade="all, delete-orphan")
    care_plan: Mapped[Optional["CarePlan"]] = relationship(back_populates="patient", uselist=False, cascade="all, delete-orphan")
    referrals: Mapped[list["Referral"]] = relationship(back_populates="patient", cascade="all, delete-orphan")
    tasks: Mapped[list["Task"]] = relationship(back_populates="patient", cascade="all, delete-orphan")
    contacts: Mapped[list["Contact"]] = relationship(
        back_populates="patient", cascade="all, delete-orphan", order_by="desc(Contact.occurred_at)"
    )
    mdt_cases: Mapped[list["MDTCase"]] = relationship(back_populates="patient", cascade="all, delete-orphan")

    @property
    def full_name(self) -> str:
        return f"{self.given_name} {self.family_name.upper()}"


class Condition(Base):
    __tablename__ = "condition"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patient.id"))
    snomed_code: Mapped[str] = mapped_column(String(20))
    display: Mapped[str] = mapped_column(String(120))
    category: Mapped[str] = mapped_column(String(30))
    onset_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    # Set when the condition was adopted from the SPR: the reconciliation that justified it, and the terminology
    # release its category and mapping were derived under (so a later release can trigger reassessment).
    reconciliation_id: Mapped[Optional[int]] = mapped_column(ForeignKey("condition_reconciliation.id"), nullable=True)
    terminology_release: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)

    patient: Mapped[Patient] = relationship(back_populates="conditions")


class ConditionReconciliation(Base):
    """Persistent record of reconciling one hospital diagnosis found in the SPR with the neighbourhood record.

    The source diagnosis is kept exactly as received. Derived values (proposed national code, mapping, category)
    keep the terminology release and policy version they were produced under, and are reassessed rather than
    silently overwritten when the terminology or the evidence changes."""

    __tablename__ = "condition_reconciliation"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patient.id"))
    source_resource_id: Mapped[str] = mapped_column(String(80))
    source_system: Mapped[str] = mapped_column(String(200))
    source_code: Mapped[str] = mapped_column(String(40))
    source_display: Mapped[str] = mapped_column(String(200))
    source_organisation: Mapped[str] = mapped_column(String(200), default="")
    proposed_code: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    proposed_display: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    mapping_equivalence: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    mapping_artefact: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    mapping_evidence: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    terminology_release: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    duplicate_assessment: Mapped[str] = mapped_column(String(30), default="not assessed")
    category: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    decision_status: Mapped[str] = mapped_column(String(30), default="Not assured")
    status: Mapped[str] = mapped_column(String(30), default="Pending reconciliation")
    reasons: Mapped[str] = mapped_column(Text, default="")
    policy_version: Mapped[str] = mapped_column(String(40), default="")
    evidence_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    assessed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    decided_by_id: Mapped[Optional[int]] = mapped_column(ForeignKey("practitioner.id"), nullable=True)
    reviewer_note: Mapped[str] = mapped_column(Text, default="")

    patient: Mapped[Patient] = relationship()
    decided_by: Mapped[Optional[Practitioner]] = relationship()


class TeamInvolvement(Base):
    __tablename__ = "team_involvement"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patient.id"))
    team_id: Mapped[int] = mapped_column(ForeignKey("care_team.id"))
    role: Mapped[str] = mapped_column(String(30), default="Contributing")
    status: Mapped[str] = mapped_column(String(20), default="Active")
    start_date: Mapped[date] = mapped_column(Date, default=date.today)
    end_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    reason: Mapped[str] = mapped_column(String(200), default="")

    patient: Mapped[Patient] = relationship(back_populates="involvements")
    team: Mapped[CareTeam] = relationship()


class CarePlan(Base):
    __tablename__ = "care_plan"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patient.id"), unique=True)
    status: Mapped[str] = mapped_column(String(20), default="Draft")
    what_matters: Mapped[str] = mapped_column(Text, default="")
    agreed_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    review_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    advance_care_plan: Mapped[bool] = mapped_column(Boolean, default=False)
    respect_form: Mapped[bool] = mapped_column(Boolean, default=False)
    preferred_place_of_death: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_by_id: Mapped[Optional[int]] = mapped_column(ForeignKey("practitioner.id"), nullable=True)
    spr_version: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    spr_published_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    patient: Mapped[Patient] = relationship(back_populates="care_plan")
    updated_by: Mapped[Optional[Practitioner]] = relationship()
    goals: Mapped[list["CarePlanGoal"]] = relationship(back_populates="care_plan", cascade="all, delete-orphan")


class CarePlanGoal(Base):
    __tablename__ = "care_plan_goal"

    id: Mapped[int] = mapped_column(primary_key=True)
    care_plan_id: Mapped[int] = mapped_column(ForeignKey("care_plan.id"))
    description: Mapped[str] = mapped_column(String(300))
    owner_team_id: Mapped[int] = mapped_column(ForeignKey("care_team.id"))
    target_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="Not started")

    care_plan: Mapped[CarePlan] = relationship(back_populates="goals")
    owner_team: Mapped[CareTeam] = relationship()


class Referral(Base):
    __tablename__ = "referral"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patient.id"))
    from_team_id: Mapped[int] = mapped_column(ForeignKey("care_team.id"))
    to_team_id: Mapped[int] = mapped_column(ForeignKey("care_team.id"))
    urgency: Mapped[str] = mapped_column(String(10), default="Routine")
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12), default="Pending")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    created_by_id: Mapped[Optional[int]] = mapped_column(ForeignKey("practitioner.id"), nullable=True)
    responded_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    response_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    patient: Mapped[Patient] = relationship(back_populates="referrals")
    from_team: Mapped[CareTeam] = relationship(foreign_keys=[from_team_id])
    to_team: Mapped[CareTeam] = relationship(foreign_keys=[to_team_id])
    created_by: Mapped[Optional[Practitioner]] = relationship()


class Task(Base):
    __tablename__ = "task"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patient.id"))
    title: Mapped[str] = mapped_column(String(200))
    team_id: Mapped[int] = mapped_column(ForeignKey("care_team.id"))
    assignee_id: Mapped[Optional[int]] = mapped_column(ForeignKey("practitioner.id"), nullable=True)
    due_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(10), default="Open")
    source: Mapped[str] = mapped_column(String(20), default="Manual")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    created_by_id: Mapped[Optional[int]] = mapped_column(ForeignKey("practitioner.id"), nullable=True)
    acknowledged_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    acknowledged_by_id: Mapped[Optional[int]] = mapped_column(ForeignKey("practitioner.id"), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    outcome: Mapped[str] = mapped_column(Text, default="")

    patient: Mapped[Patient] = relationship(back_populates="tasks")
    team: Mapped[CareTeam] = relationship()
    assignee: Mapped[Optional[Practitioner]] = relationship(foreign_keys=[assignee_id])
    created_by: Mapped[Optional[Practitioner]] = relationship(foreign_keys=[created_by_id])
    acknowledged_by: Mapped[Optional[Practitioner]] = relationship(foreign_keys=[acknowledged_by_id])


class Contact(Base):
    __tablename__ = "contact"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patient.id"))
    practitioner_id: Mapped[int] = mapped_column(ForeignKey("practitioner.id"))
    contact_type: Mapped[str] = mapped_column(String(30))
    occurred_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    summary: Mapped[str] = mapped_column(Text)

    patient: Mapped[Patient] = relationship(back_populates="contacts")
    practitioner: Mapped[Practitioner] = relationship()


class MDTMeeting(Base):
    __tablename__ = "mdt_meeting"

    id: Mapped[int] = mapped_column(primary_key=True)
    neighbourhood_id: Mapped[int] = mapped_column(ForeignKey("neighbourhood.id"))
    title: Mapped[str] = mapped_column(String(120))
    scheduled_for: Mapped[datetime] = mapped_column(DateTime)
    location: Mapped[str] = mapped_column(String(120), default="")
    status: Mapped[str] = mapped_column(String(12), default="Planned")

    cases: Mapped[list["MDTCase"]] = relationship(back_populates="meeting", cascade="all, delete-orphan")


class MDTCase(Base):
    __tablename__ = "mdt_case"

    id: Mapped[int] = mapped_column(primary_key=True)
    meeting_id: Mapped[int] = mapped_column(ForeignKey("mdt_meeting.id"))
    patient_id: Mapped[int] = mapped_column(ForeignKey("patient.id"))
    reason: Mapped[str] = mapped_column(String(300))
    discussion: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    outcome: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="Listed")

    meeting: Mapped[MDTMeeting] = relationship(back_populates="cases")
    patient: Mapped[Patient] = relationship(back_populates="mdt_cases")


class EventInbox(Base):
    """A lightweight event notification received from the event notification service."""

    __tablename__ = "event_inbox"

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    event_type: Mapped[str] = mapped_column(String(60))
    nhs_number: Mapped[str] = mapped_column(String(10))
    occurred_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    source: Mapped[str] = mapped_column(String(200), default="")
    dataref: Mapped[str] = mapped_column(String(300), default="")
    patient_id: Mapped[Optional[int]] = mapped_column(ForeignKey("patient.id"), nullable=True)
    # Lifecycle: Received, Assigned (task created), Acknowledged, Completed (with an outcome), Escalated
    # (not acknowledged in time); or Not on caseload / Ignored. Creating a task is not completing the action.
    status: Mapped[str] = mapped_column(String(20), default="Received")
    action_taken: Mapped[str] = mapped_column(Text, default="")
    task_id: Mapped[Optional[int]] = mapped_column(ForeignKey("task.id"), nullable=True)
    assigned_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    escalated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    patient: Mapped[Optional[Patient]] = relationship()
    task: Mapped[Optional["Task"]] = relationship()


class AccessGrant(Base):
    """Time-limited emergency ("break-glass") access to a restricted record."""

    __tablename__ = "access_grant"

    id: Mapped[int] = mapped_column(primary_key=True)
    practitioner_id: Mapped[int] = mapped_column(ForeignKey("practitioner.id"))
    patient_id: Mapped[int] = mapped_column(ForeignKey("patient.id"))
    reason: Mapped[str] = mapped_column(Text)
    granted_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime)


class AuditEvent(Base):
    __tablename__ = "audit_event"

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=_now, index=True)
    practitioner_id: Mapped[Optional[int]] = mapped_column(ForeignKey("practitioner.id"), nullable=True)
    patient_id: Mapped[Optional[int]] = mapped_column(ForeignKey("patient.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(60))
    detail: Mapped[str] = mapped_column(Text, default="")
    break_glass: Mapped[bool] = mapped_column(Boolean, default=False)

    practitioner: Mapped[Optional[Practitioner]] = relationship()
    patient: Mapped[Optional[Patient]] = relationship()
