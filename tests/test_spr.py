"""Interoperability between the neighbourhood application and the simulated SPR."""
import pytest
from fastapi.testclient import TestClient

from app import models as m
from app import spr_client
from app.db import SessionLocal
from app.main import app
from app.services import access_basis
from spr.main import AUDIT, CAREPLANS, STORE
from spr.main import app as spr_app


@pytest.fixture(scope="module")
def client():
    with TestClient(spr_app) as spr, TestClient(app) as c:
        spr_client.set_client(spr)
        yield c, spr
        spr_client.set_client(None)


def login(c, short, idx=0):
    with SessionLocal() as db:
        u = db.query(m.CareTeam).filter_by(short_name=short).one().practitioners[idx]
    c.cookies.clear()
    c.post("/login", data={"practitioner_id": u.id})
    return u.id


def visible_patient(short, predicate=lambda p: True):
    with SessionLocal() as db:
        u = db.query(m.CareTeam).filter_by(short_name=short).one().practitioners[0]
        for p in db.query(m.Patient).all():
            if access_basis(db, u, p) and p.nhs_number in STORE and predicate(p):
                return p.id, p.nhs_number
    raise AssertionError("no suitable patient")


def test_record_shows_spr_panel_and_spr_audits_relationship(client):
    c, _ = client
    login(c, "RMG")
    pid, nhs = visible_patient("RMG")
    page = c.get(f"/patients/{pid}").text
    assert "From the Single Patient Record" in page and "access tier <strong>clinical</strong>" in page
    assert f"/patient-view/{nhs}" in page and "Open the person's view" in page
    entry = next(e for e in AUDIT if e["nhs"] == nhs and e["action"] == "Patient summary retrieved")
    assert "Registered GP practice" in entry["detail"] or "basis" in entry["detail"]


def test_support_tier_sees_less(client):
    c, _ = client
    login(c, "SPW")
    pid, _ = visible_patient("SPW")
    page = c.get(f"/patients/{pid}").text
    assert "Withheld for access tier &#39;support&#39;" in page or "Withheld for access tier 'support'" in page
    assert "Current medicines" not in page


def test_spr_refuses_without_relationship(client):
    _, spr = client
    nhs = next(iter(STORE))
    r = spr.get("/fhir/Patient/$summary", params={"identifier": nhs}, headers={"X-SPR-Role-Tier": "clinical"})
    assert r.status_code == 403 and r.json()["resourceType"] == "OperationOutcome"


def test_publish_patient_contribution_and_adopt(client):
    c, spr = client
    login(c, "SPoA")
    pid, nhs = visible_patient("SPoA", lambda p: p.care_plan is not None)
    r = c.post(f"/patients/{pid}/spr/publish")
    assert "Published to the SPR as version 1" in r.text
    assert CAREPLANS[nhs]["meta"]["versionId"] == "1"

    spr.post(f"/patient-view/{nhs}/what-matters", data={"text": "To be home in time for my granddaughter's birthday"})
    page = c.get(f"/patients/{pid}").text
    assert "has updated" in page and "granddaughter" in page

    r = c.post(f"/patients/{pid}/spr/accept", data={"text": "To be home in time for my granddaughter's birthday"})
    assert "version 2" in r.text
    with SessionLocal() as db:
        assert "granddaughter" in db.get(m.Patient, pid).care_plan.what_matters
    cp = CAREPLANS[nhs]
    assert cp["description"].startswith("To be home") and any(
        n.get("authorReference", {}).get("type") == "Patient" for n in cp["note"])
    assert "has updated" not in c.get(f"/patients/{pid}").text


def test_reconcile_condition_from_spr(client):
    c, _ = client
    login(c, "RMG")
    from app.spr_client import fetch
    with SessionLocal() as db:
        u = db.query(m.CareTeam).filter_by(short_name="RMG").one().practitioners[0]
        target = None
        for p in db.query(m.Patient).all():
            basis = access_basis(db, u, p)
            if basis and p.nhs_number in STORE:
                v = fetch(u, p, basis)
                if v.ok and v.not_in_neighbourhood:
                    target = (p.id, v.not_in_neighbourhood[0])
                    break
    assert target, "seed should contain a hospital diagnosis missing from the neighbourhood record"
    pid, cond = target
    # Changed expectation: the server no longer accepts a browser-submitted code and display; it retrieves the
    # referenced source diagnosis from the SPR and applies the reconciliation policy.
    assert c.post(f"/patients/{pid}/spr/adopt-condition", data={"snomed_code": "44054006", "display": "x"}).status_code == 400
    r = c.post(f"/patients/{pid}/spr/adopt-condition", data={"resource_id": cond["id"], "confirm_mapping": "1"})
    assert r.status_code == 200
    with SessionLocal() as db:
        rec = db.query(m.ConditionReconciliation).filter_by(patient_id=pid, source_resource_id=cond["id"]).one()
        adopted = any(x.reconciliation_id == rec.id for x in db.get(m.Patient, pid).conditions)
        assert (rec.status == "Adopted") == adopted
        assert rec.policy_version.startswith("NHC-DC-05-instance") and rec.source_code == cond["code"]


def test_unknown_to_spr_degrades_gracefully(client):
    c, _ = client
    login(c, "ELM")
    with SessionLocal() as db:
        practice_id = db.query(m.CareTeam).filter_by(short_name="ELM").one().id
    r = c.post("/patients", data={"given_name": "New", "family_name": "Arrival", "nhs_number": "999 000 0026",
                                  "date_of_birth": "1950-02-02", "sex": "Male", "registered_practice_id": practice_id,
                                  "consent_to_share": "on"})
    assert r.status_code == 200 and "No SPR record found" in r.text
    assert "/patient-view/9990000026" not in r.text  # no link to a view the SPR cannot show
