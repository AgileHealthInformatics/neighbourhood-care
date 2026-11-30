"""RES-09, RES-10, RES-13, SR-08, SR-09, DO-08, DO-09: individual reconciliation under the versioned policy."""
import pytest
from fastapi.testclient import TestClient

from app import models as m
from app import reconciliation as recon
from app import spr_client
from app.db import SessionLocal
from app.main import app, resilience_tick
from app.services import access_basis, risk
from conftest import failing_client
from spr import main as spr_main
from spr.data import LOCAL_DX
from terminology import client as tc


@pytest.fixture(scope="module")
def client():
    with TestClient(spr_main.app) as spr, TestClient(app) as c:
        spr_client.set_client(spr)
        yield c
        spr_client.set_client(None)
        tc.set_client(None)


def _candidate(c, local_code=False):
    """Log in as a GP team member and find a patient with a hospital diagnosis to reconcile."""
    with SessionLocal() as db:
        u = db.query(m.CareTeam).filter_by(short_name="RMG").one().practitioners[0]
        for p in db.query(m.Patient).all():
            basis = access_basis(db, u, p)
            if not basis or p.nhs_number not in spr_main.STORE:
                continue
            v = spr_client.fetch(u, p, basis)
            for item in (v.not_in_neighbourhood if v.ok else []):
                if (item["system_url"] == LOCAL_DX) == local_code and (item["snomed"] or local_code):
                    c.cookies.clear()
                    c.post("/login", data={"practitioner_id": u.id})
                    return p.id, item
    raise AssertionError("no candidate in the synthetic data")


def test_adoption_deferred_when_terminology_unavailable(client):  # RES-09, RES-10, SR-08
    pid, item = _candidate(client)
    with SessionLocal() as db:
        p = db.get(m.Patient, pid)
        before = (risk(p).score, sorted(c.snomed_code for c in p.conditions))
    tc.set_client(failing_client())
    try:
        r = client.post(f"/patients/{pid}/spr/adopt-condition", data={"resource_id": item["id"], "confirm_mapping": "1"})
        assert "Not adopted" in r.text and "unchanged" in r.text
    finally:
        tc.set_client(None)
    with SessionLocal() as db:
        p = db.get(m.Patient, pid)
        assert (risk(p).score, sorted(c.snomed_code for c in p.conditions)) == before
        rec = recon.find(db, pid, item["id"])
        assert rec.status == "Pending reconciliation" and rec.decision_status == "Not assured"
        assert rec.source_code == item["code"] and rec.category is None


def test_restoration_reassesses_pending(client):  # RES-13, SR-09
    tc.set_client(None)
    result = resilience_tick()
    assert result["terminology"] == "IN_PROCESS"
    with SessionLocal() as db:
        recs = db.query(m.ConditionReconciliation).filter(m.ConditionReconciliation.decision_status != "Not assured").all()
        assert recs and all(r.status in ("Ready for review", "Not adoptable") for r in recs if r.status != "Adopted")


def test_server_enforces_policy_not_the_button(client):
    pid, item = _candidate(client)
    assert client.post(f"/patients/{pid}/spr/adopt-condition", data={"snomed_code": "44054006", "display": "x"}).status_code == 400
    assert "Not reconciled" in client.post(f"/patients/{pid}/spr/adopt-condition", data={"resource_id": "Condition-nope"}).text


def test_non_equivalent_mapping_needs_confirmation(client):
    with SessionLocal() as db:
        local = set()
    a = recon.assess("http://hl7.org/fhir/sid/icd-10", "I48.9", "AF", "Riverside General", "c1", local)
    assert a["decision"] == "Conditionally supported" and a["needs_confirmation"]
    a2 = recon.assess("http://hl7.org/fhir/sid/icd-10", "I48.9", "AF", "Riverside General", "c1", local, confirmed=True)
    assert a2["decision"] == "Supported"


def test_duplicate_or_no_national_code_is_unsupported():  # DO-08 at instance level
    a = recon.assess("http://snomed.info/sct", "49436004", "AF", "Riverside General", "c2", {"698247007"})
    assert a["decision"] == "Unsupported" and a["duplicate"] == "possible-duplicate"
    b = recon.assess(LOCAL_DX, "RGH-DX-0890", "Social admission", "Riverside General", "c3", set())
    assert b["decision"] == "Unsupported"


def test_supported_adoption_records_policy_and_release(client):
    pid, item = _candidate(client)
    r = client.post(f"/patients/{pid}/spr/adopt-condition", data={"resource_id": item["id"], "confirm_mapping": "1"})
    with SessionLocal() as db:
        rec = recon.find(db, pid, item["id"])
        if rec.status == "Adopted":
            cond = next(c for c in db.get(m.Patient, pid).conditions if c.reconciliation_id == rec.id)
            assert cond.terminology_release == "2026.1" and rec.policy_version == recon.POLICY_ID and cond.category
        assert r.status_code == 200


def test_individual_and_caseload_assurance_differ():  # DO-09
    from catalogue import checks
    rep = checks.run(record=False)
    dc5 = {q.requirement: q for q in rep.requirements if q.context == "NHC-DC-05"}
    assert dc5["R1"].scope.startswith("Caseload") and dc5["R4"].scope == "Process"
    assert next(d for d in rep.decisions if d["id"] == "NHC-DC-05")["status"] == "Unsupported"
    assert "R2" in next(d for d in rep.decisions if d["id"] == "NHC-DC-05")["blocking"]  # DO-08: duplicates, not coding


def test_release_change_flags_adopted_diagnoses():  # SR-10
    with SessionLocal() as db:
        p = db.query(m.Patient).first()
        rec = m.ConditionReconciliation(patient_id=p.id, source_resource_id="test-frailty", source_system=LOCAL_DX,
                                        source_code="RGH-DX-0457", source_display="Frailty syndrome",
                                        source_organisation="Riverside General", proposed_code="248279007",
                                        mapping_equivalence="equivalent", terminology_release="2026.1", status="Adopted")
        db.add(rec)
        db.commit()
        from terminology import content as T, engine as E
        E.reload("2026.2")
        try:
            note = recon.check_adopted(db, rec)
            assert rec.status == "Reassessment required" and "inexact" in note and "2026.1" in note
        finally:
            E.reload("2026.1")
        db.delete(rec)
        db.commit()
