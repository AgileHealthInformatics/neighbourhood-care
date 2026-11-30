"""Reconciling hospital diagnoses found in the SPR with the neighbourhood record.

The decision to adopt a diagnosis is governed by a versioned policy that is managed in
the metadata catalogue and distributed to this application as configuration
(catalogue/policies/NHC-DC-05-instance.json). The application enforces it locally, so
adoption never waits on a call to the catalogue, and records the policy version and the
evidence used. The catalogue later assesses whether the application behaved consistently
with the policy.

Evidence is gathered from the terminology service for the individual diagnosis. A
terminology operation that cannot be completed produces an UNAVAILABLE (or STALE)
outcome, never a negative finding, so the decision becomes "Not assured" and the
diagnosis waits as pending reconciliation instead of silently changing the person's
cohort or risk.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from catalogue import decision_engine as D
from terminology import client as terminology
from terminology.content import BASE as TERM_BASE, ICD10, LOCAL_DX, SNOMED

from . import models as m

POLICY_PATH = Path(__file__).resolve().parent.parent / "catalogue" / "policies" / "NHC-DC-05-instance.json"
POLICY = json.loads(POLICY_PATH.read_text())
POLICY_ID = f"{POLICY['policy']} v{POLICY['version']}"
MAPS = {ICD10: f"{TERM_BASE}/ConceptMap/icd10-to-snomed", LOCAL_DX: f"{TERM_BASE}/ConceptMap/riverside-general-to-snomed"}
OPEN_STATUSES = ("Pending reconciliation", "Ready for review", "Reassessment required")
STATUS_FOR = {D.SUPPORTED: "Ready for review", D.CONDITIONALLY: "Ready for review",
              D.NOT_ASSURED: "Pending reconciliation", D.UNSUPPORTED: "Not adoptable"}


def _now() -> datetime:
    return datetime.now().replace(microsecond=0)


def assess(source_system: str, source_code: str, source_display: str, source_org: str, source_resource_id: str,
           local_codes: set[str], confirmed: bool = False) -> dict:
    """Gather instance evidence for one diagnosis and apply the policy. Returns a dict with the decision, each
    requirement's outcome and the derived values (proposed code, mapping, category) with their provenance."""
    req = {r["id"]: r for r in POLICY["requirements"]}
    out: dict = {"policy": POLICY_ID, "assessed_at": _now().isoformat(), "operations": [], "release": None}
    outcomes: dict[str, tuple[str, str]] = {}
    used = []

    def note(r: terminology.TerminologyResult, what: str):
        used.append(r)
        out["operations"].append({"operation": what, "status": r.status, "source": r.source, "release": r.release,
                                  "cache_age_seconds": r.cache_age_seconds, "message": r.message or ""})
        if r.release:
            out["release"] = r.release

    target = display = equivalence = artefact = None
    if source_system == SNOMED:
        target, display, equivalence = source_code, source_display, "native"
        v = terminology.validate_code(SNOMED, source_code)
        note(v, "validate source code")
        if not v.ok:
            outcomes["I1"] = (D.outcome_for_terminology(v.status), f"Validation of SNOMED CT {source_code} could not be performed ({v.status}).")
        elif not v.value["result"]:
            outcomes["I1"] = (D.FAIL, f"SNOMED CT {source_code} is not a known concept.")
        else:
            outcomes["I1"] = (D.PASS, "Native SNOMED CT code, validated.")
    elif source_system in MAPS:
        t = terminology.translate(source_system, source_code, SNOMED, MAPS[source_system])
        note(t, "translate to SNOMED CT")
        if not t.ok:
            outcomes["I1"] = (D.outcome_for_terminology(t.status), f"Translation could not be performed ({t.status}). "
                              "Whether a national equivalent exists has not been determined.")
        else:
            match = next((x for x in t.value["match"] if x["equivalence"] not in ("unmatched", None) and x["concept"]), None)
            if not match:
                outcomes["I1"] = (D.FAIL, "The terminology service established that there is no national mapping "
                                          f"({t.value.get('message') or 'unmatched'}).")
            else:
                target, display = match["concept"]["code"], match["concept"].get("display")
                equivalence = match["equivalence"]
                artefact = f"{t.concept_map}|{t.concept_map_version or ''}"
                outcomes["I1"] = (D.PASS, f"Mapped to SNOMED CT {target} using {artefact.split('/')[-1]}"
                                          f" ({'cached evidence' if t.cached else 'live'}).")
    else:
        outcomes["I1"] = (D.FAIL, "Code system is not recognised by the terminology service.")

    # I2: equivalence
    if equivalence in ("native", "equivalent"):
        outcomes["I2"] = (D.PASS, "Native code or equivalent mapping.")
    elif equivalence:
        outcomes["I2"] = (D.PASS if confirmed else D.FAIL,
                          f"Mapping is {equivalence}, not equivalent." + (" A practitioner confirmed the national concept." if confirmed else ""))
    else:
        outcomes["I2"] = (D.NOT_APPLICABLE if outcomes["I1"][0] == D.FAIL else outcomes["I1"][0], "No national code to compare.")

    # I3: duplicate assessment against the neighbourhood record
    if target:
        dup, failed = None, None
        for local in sorted(local_codes):
            for a, b in ((target, local), (local, target)):
                r = terminology.subsumes(a, b)
                if not r.ok or r.value is None:
                    failed = failed or r
                    continue
                if r.value in ("equivalent", "subsumed-by"):
                    dup = local
            if dup:
                break
        if failed is not None:
            note(failed, "duplicate assessment ($subsumes)")
        if dup:
            outcomes["I3"] = (D.FAIL, f"Overlaps SNOMED CT {dup}, already in the neighbourhood record.")
            out["duplicate"] = "possible-duplicate"
        elif failed is not None:
            outcomes["I3"] = (D.outcome_for_terminology(failed.status) if failed.status != "SUCCESS" else D.UNKNOWN,
                              f"Duplicate assessment could not be completed ({failed.status}). Absence of a finding is not "
                              "evidence of no duplicate.")
            out["duplicate"] = "unknown"
        else:
            outcomes["I3"] = (D.PASS, f"Completed against {len(local_codes)} recorded condition(s): no overlap.")
            out["duplicate"] = "none-found"
    else:
        outcomes["I3"] = (D.NOT_ASSESSED if outcomes["I1"][0] != D.FAIL else D.NOT_APPLICABLE,
                          "Cannot be assessed without a national code.")
        out["duplicate"] = "not assessed"

    # I4: category by value set membership
    category = None
    if target:
        c = terminology.classify(target)
        note(c, "classify by value set membership")
        if c.ok:
            category = c.value
            outcomes["I4"] = (D.PASS, f"Priority condition group: {category}.")
        else:
            outcomes["I4"] = (D.outcome_for_terminology(c.status), "Membership could not be established. No default "
                                                                   "category is assigned.")
    else:
        outcomes["I4"] = (D.NOT_ASSESSED if outcomes["I1"][0] != D.FAIL else D.NOT_APPLICABLE, "No national code.")

    # I5: provenance
    outcomes["I5"] = ((D.PASS, "Source organisation, resource and original coding recorded.")
                      if source_org and source_resource_id and source_code else (D.FAIL, "Provenance incomplete."))

    # I6: currency of terminology evidence
    statuses = {r.status for r in used}
    if not used:
        outcomes["I6"] = (D.NOT_APPLICABLE, "No terminology evidence used.")
    elif statuses <= {"SUCCESS"}:
        cached = [r for r in used if r.cached]
        outcomes["I6"] = (D.PASS, "All evidence live." if not cached else
                          f"{len(cached)} result(s) from cached evidence within the permitted age, current release.")
    elif statuses & {"STALE_CACHE", "VERSION_MISMATCH"}:
        outcomes["I6"] = (D.STALE, "Some evidence is beyond its permitted age or from another terminology release.")
    else:
        outcomes["I6"] = (D.UNAVAILABLE, "Some terminology operations could not be completed.")

    items = [D.Assessed(i, req[i]["criticality"], outcomes[i][0], req[i]["text"], req[i].get("mitigation", ""),
                        outcomes[i][1]) for i in ("I1", "I2", "I3", "I4", "I5", "I6")]
    decision = D.decide(items)
    out.update(decision=decision.status, explanation=decision.explanation, restrictions=decision.restrictions,
               requirements=[{"id": i.id, "criticality": i.criticality, "outcome": i.outcome, "text": i.text,
                              "detail": i.detail, "mitigation": i.mitigation} for i in items],
               proposed_code=target, proposed_display=display, equivalence=equivalence, artefact=artefact,
               evidence="cache" if any(r.cached for r in used) else ("live" if used else None), category=category,
               needs_confirmation=decision.status == D.CONDITIONALLY)
    return out


def assess_item(item: dict, local_codes: set[str], confirmed: bool = False) -> dict:
    """Assess an SPR condition item (from spr_client.condition_item)."""
    return assess(item["system_url"], item["code"], item.get("original_display") or item["display"], item["source_long"],
                  item["id"], local_codes, confirmed)


def apply(rec: m.ConditionReconciliation, a: dict) -> None:
    rec.proposed_code, rec.proposed_display = a["proposed_code"], a["proposed_display"]
    rec.mapping_equivalence, rec.mapping_artefact, rec.mapping_evidence = a["equivalence"], a["artefact"], a["evidence"]
    rec.terminology_release, rec.category = a["release"], a["category"]
    rec.duplicate_assessment = a.get("duplicate", "not assessed")
    rec.decision_status, rec.policy_version = a["decision"], a["policy"]
    rec.reasons = "; ".join(f"{r['id']} {r['outcome']}: {r['detail']}" for r in a["requirements"]
                            if r["outcome"] not in (D.PASS, D.NOT_APPLICABLE))
    rec.evidence_json = json.dumps(a)
    rec.assessed_at = _now()


def find(db: Session, patient_id: int, resource_id: str) -> Optional[m.ConditionReconciliation]:
    return db.scalar(select(m.ConditionReconciliation).where(m.ConditionReconciliation.patient_id == patient_id,
                                                             m.ConditionReconciliation.source_resource_id == resource_id))


def reassess(db: Session, rec: m.ConditionReconciliation) -> str:
    """Re-run the policy for an open reconciliation, from the stored source coding (which never changes)."""
    p = rec.patient
    local = {c.snomed_code for c in p.conditions if c.reconciliation_id != rec.id}
    a = assess(rec.source_system, rec.source_code, rec.source_display, rec.source_organisation, rec.source_resource_id,
               local)
    before = rec.status
    apply(rec, a)
    if rec.status != "Adopted":
        rec.status = STATUS_FOR.get(a["decision"], "Pending reconciliation")
    return before


def check_adopted(db: Session, rec: m.ConditionReconciliation) -> Optional[str]:
    """For an adopted diagnosis, detect terminology change since adoption. The adopted condition and the source are
    left as they are; the reconciliation is marked for reassessment and the reason recorded."""
    if rec.source_system == SNOMED:
        return None
    t = terminology.translate(rec.source_system, rec.source_code, SNOMED, MAPS.get(rec.source_system, ""))
    if not t.ok or t.release == rec.terminology_release:
        return None
    match = next((x for x in t.value["match"] if x["equivalence"] not in ("unmatched", None) and x["concept"]), None)
    now = (match["concept"]["code"], match["equivalence"]) if match else (None, "unmatched")
    if now != (rec.proposed_code, rec.mapping_equivalence):
        rec.status = "Reassessment required"
        rec.reasons = (f"Terminology release {t.release} changed the mapping of {rec.source_code} from "
                       f"{rec.proposed_code} ({rec.mapping_equivalence}, release {rec.terminology_release}) to "
                       f"{now[0] or 'no target'} ({now[1]}). The adopted condition and its category were derived under "
                       f"release {rec.terminology_release} and need review.")
        return rec.reasons
    rec.terminology_release = t.release  # same meaning under the new release
    return None


def reassess_all(db: Session) -> dict:
    """Run after terminology recovery or a release change: re-evaluate open reconciliations and check adopted ones."""
    opened = list(db.scalars(select(m.ConditionReconciliation).where(m.ConditionReconciliation.status.in_(
        ("Pending reconciliation", "Ready for review")))))
    changed = 0
    for rec in opened:
        before = reassess(db, rec)
        changed += before != rec.status
    flagged = 0
    for rec in db.scalars(select(m.ConditionReconciliation).where(m.ConditionReconciliation.status == "Adopted")):
        if check_adopted(db, rec):
            flagged += 1
    db.commit()
    return {"reassessed": len(opened), "changed": changed, "flagged_for_reassessment": flagged}
