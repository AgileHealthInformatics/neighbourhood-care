"""Semantic assurance and assessment history: persistence and rules.

Reviews registered through the demonstration workflow, and every assessment run, are kept in catalogue-owned
tables in the existing PostgreSQL service (CATALOGUE_DATABASE_URL or DATABASE_URL), or in memory when neither is
set. No additional database service is introduced.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime
from typing import Optional

from sqlalchemy import (Boolean, Column, DateTime, Integer, MetaData, String, Table, Text, create_engine, insert,
                        select)
from sqlalchemy.pool import StaticPool

from . import assurance_content as AC
from . import content as C
from .model import REVIEW

META = MetaData()
RUNS = Table("catalogue_assessment_run", META,
             Column("id", Integer, primary_key=True), Column("run_at", DateTime), Column("label", String(120)),
             Column("source", String(200)), Column("terminology_release", String(20)),
             Column("terminology_state", String(30)), Column("service_states", Text), Column("decisions", Text),
             Column("outcomes", Text), Column("summary", Text))
REVIEWS = Table("catalogue_review", META,
                Column("id", Integer, primary_key=True), Column("assessment", String(20)), Column("reviewer", String(20)),
                Column("role", String(40)), Column("decision", String(20)), Column("comment", Text),
                Column("date", String(20)), Column("simulated", Boolean), Column("created_at", DateTime))
_engine = None


def engine():
    global _engine
    if _engine is None:
        url = os.getenv("CATALOGUE_DATABASE_URL") or os.getenv("CATALOGUE_NCC_DATABASE_URL") or os.getenv("DATABASE_URL")
        _engine = (create_engine(url, pool_pre_ping=True) if url else
                   create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool))
        META.create_all(_engine)
    return _engine


def reset_engine() -> None:
    global _engine
    if _engine is not None:
        _engine.dispose()
    _engine = None


# --------------------------------------------------------------------------- bindings and assessments

BINDINGS = {b.id: (e, b) for e in C.DATA_ELEMENTS for b in e.bindings}


def all_reviews() -> list[dict]:
    seeded = [{"id": r.id, "assessment": r.assessment, "reviewer": r.reviewer, "role": r.role, "decision": r.decision,
               "comment": r.comment, "date": r.date, "simulated": AC.PEOPLE[r.reviewer].simulated, "seeded": True}
              for r in AC.REVIEWS]
    try:
        with engine().connect() as c:
            stored = [{**dict(row._mapping), "id": f"NHC-RV-{100 + row.id}", "seeded": False}
                      for row in c.execute(select(REVIEWS).order_by(REVIEWS.c.id))]
    except Exception:
        stored = []
    return seeded + stored


def review_status(assessment_id: str, reviews: Optional[list] = None) -> str:
    """unreviewed, self-reviewed, peer-reviewed or independently reviewed. Only an external, non-simulated reviewer can
    make an assessment independently reviewed; synthetic users never can."""
    a = AC.AS[assessment_id]
    rs = [r for r in (reviews if reviews is not None else all_reviews()) if r["assessment"] == assessment_id
          and r["decision"] in ("accept", "challenge", "reject")]
    if any(not r["simulated"] and getattr(AC.PEOPLE.get(r["reviewer"]), "external", False) and r["reviewer"] != a.assessor
           for r in rs):
        return "independently reviewed"
    if any(r["reviewer"] != a.assessor for r in rs):
        return "peer-reviewed"
    if rs:
        return "self-reviewed"
    return a.review_status if a.review_status in ("unreviewed", "self-reviewed") else "unreviewed"


def add_review(assessment_id: str, reviewer_id: str, decision: str, comment: str) -> tuple[bool, str]:
    """Register a review in the demonstration workflow, enforcing separation of duties."""
    if assessment_id not in AC.AS:
        return False, "Unknown assessment."
    a = AC.AS[assessment_id]
    person = AC.PEOPLE.get(reviewer_id)
    if not person or person.id == "NHC-AP-90":
        return False, "Unknown reviewer. Automated processes cannot review."
    if decision not in ("accept", "challenge", "reject"):
        return False, "Decision must be accept, challenge or reject."
    if reviewer_id == a.assessor:
        return False, f"{person.name} made this assessment and cannot review their own work."
    if reviewer_id == AC.DECLARED_BY and person.role == "metadata steward":
        return False, f"{person.name} declared the fidelity being assessed and cannot approve their own claim."
    if len(comment.strip()) < 10:
        return False, "Give a reason of at least ten characters."
    with engine().begin() as c:
        c.execute(insert(REVIEWS).values(assessment=assessment_id, reviewer=reviewer_id, role=person.role,
                                         decision=decision, comment=comment.strip(),
                                         date=datetime.now().date().isoformat(), simulated=person.simulated,
                                         created_at=datetime.now().replace(microsecond=0)))
    note = (" Recorded as peer review by a synthetic user: simulated separation of duties, not independent assurance."
            if person.simulated else "")
    return True, f"Review recorded ({decision}).{note}"


def _versions_now() -> dict:
    """Current versions of terminology artefacts named in validity conditions, from the terminology service."""
    from terminology import client as terminology
    out = {}
    for kind, rid in (("ConceptMap", "icd10-to-snomed"), ("ConceptMap", "riverside-general-to-snomed")):
        r = terminology.read(kind, rid)
        out[f"{kind}/{rid}"] = (r.value or {}).get("version") if r.ok else None
    return out


_COND = re.compile(r"^(ConceptMap|CodeSystem|ValueSet)/([\w-]+) version (\S+)$")


def validity(assessment_id: str, versions: Optional[dict] = None) -> dict:
    """Check an assessment's validity conditions against the current terminology versions."""
    a = AC.AS[assessment_id]
    versions = versions if versions is not None else _versions_now()
    broken, unknown = [], []
    for cond in a.validity_conditions:
        m = _COND.match(cond)
        if not m:
            continue
        key = f"{m.group(1)}/{m.group(2)}"
        now = versions.get(key)
        if now is None:
            unknown.append(f"{key}: current version cannot be established")
        elif now != m.group(3):
            broken.append(f"{key} is now version {now}; assessed against {m.group(3)}")
    state = "invalidated" if broken else ("cannot be checked" if unknown else "valid")
    return {"state": state, "broken": broken, "unknown": unknown}


def binding_assurance(binding_id: str, reviews: Optional[list] = None, versions: Optional[dict] = None) -> dict:
    """Declared fidelity, verification outcome and review status for one binding, kept as three dimensions."""
    e, b = BINDINGS[binding_id]
    reviews = reviews if reviews is not None else all_reviews()
    assessments = [a for a in AC.ASSESSMENTS if a.binding == binding_id]
    rows = []
    for a in assessments:
        rows.append({"a": a, "review": review_status(a.id, reviews), "validity": validity(a.id, versions),
                     "semantic": a.method in AC.SEMANTIC_METHODS, "current_version": a.binding_version == b.version})
    relevant = [r for r in rows if r["a"].claimed_fidelity == b.fidelity and r["semantic"] and r["current_version"]
                and r["validity"]["state"] != "invalidated"]
    outcomes = {r["a"].outcome for r in relevant}
    verification = ("contradicted" if "contradicted" in outcomes else "supported" if "supported" in outcomes else
                    "inconclusive" if "inconclusive" in outcomes else "not tested")
    order = list(REVIEW)
    review = max((r["review"] for r in relevant), key=order.index, default="unreviewed")
    invalidated = [r for r in rows if r["validity"]["state"] == "invalidated"]
    return {"binding": b, "element": e, "declared": b.fidelity, "verification": verification, "review": review,
            "assessments": rows, "invalidated": invalidated,
            "unverified_exact": b.fidelity == "exact" and verification != "supported",
            "technical_only": bool(rows) and not any(r["semantic"] for r in rows)}


# --------------------------------------------------------------------------- history

def record_run(report, label: str = "") -> Optional[int]:
    decisions = {d["id"]: d["status"] for d in report.decisions}
    outcomes = {f"{q.context} {q.requirement}": q.outcome for q in report.requirements}
    summary = {"decisions": {}, "outcomes": {}}
    for st in decisions.values():
        summary["decisions"][st] = summary["decisions"].get(st, 0) + 1
    for oc in outcomes.values():
        summary["outcomes"][oc] = summary["outcomes"].get(oc, 0) + 1
    term = report.services.get("TERM", {})
    try:
        with engine().begin() as c:
            res = c.execute(insert(RUNS).values(run_at=report.run_at, label=label or report.label, source=report.source,
                                                terminology_release=term.get("release"),
                                                terminology_state=term.get("state"),
                                                service_states=json.dumps(report.services, default=str),
                                                decisions=json.dumps(decisions), outcomes=json.dumps(outcomes),
                                                summary=json.dumps(summary)))
            return res.inserted_primary_key[0]
    except Exception:
        return None


def runs(limit: int = 50) -> list[dict]:
    try:
        with engine().connect() as c:
            rows = c.execute(select(RUNS).order_by(RUNS.c.id.desc()).limit(limit)).all()
    except Exception:
        return []
    out = []
    for r in rows:
        d = dict(r._mapping)
        for k in ("service_states", "decisions", "outcomes", "summary"):
            d[k] = json.loads(d[k] or "{}")
        out.append(d)
    return out


def get_run(run_id: int) -> Optional[dict]:
    return next((r for r in runs(1000) if r["id"] == run_id), None)
