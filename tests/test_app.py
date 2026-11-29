"""End-to-end tests against an isolated SQLite database."""
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import models as m  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.services import access_basis, is_valid_nhs_number  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def login_as(client, team_short, index=0):
    with SessionLocal() as db:
        team = db.query(m.CareTeam).filter_by(short_name=team_short).one()
        pid = team.practitioners[index].id
    client.cookies.clear()
    client.post("/login", data={"practitioner_id": pid})
    return pid


def restricted_for(team_short):
    """A patient the given team cannot see, or None."""
    with SessionLocal() as db:
        team = db.query(m.CareTeam).filter_by(short_name=team_short).one()
        user = team.practitioners[0]
        for p in db.query(m.Patient).all():
            if access_basis(db, user, p) is None:
                return p.id
    return None


def test_requires_login(client):
    client.cookies.clear()
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_seed_nhs_numbers_valid():
    with SessionLocal() as db:
        numbers = [p.nhs_number for p in db.query(m.Patient).all()]
    assert len(numbers) == 44
    assert all(n.startswith("999") and is_valid_nhs_number(n) for n in numbers)


@pytest.mark.parametrize("path", ["/", "/patients", "/patients/new", "/referrals", "/tasks", "/mdt", "/mdt/1",
                                  "/teams", "/audit", "/api/patients"])
def test_pages_render(client, path):
    login_as(client, "SPoA")
    assert client.get(path).status_code == 200


def test_restricted_record_and_break_glass(client):
    login_as(client, "SPW")
    pid = restricted_for("SPW")
    assert pid, "seed should include at least one restricted record for the link worker"
    assert client.get(f"/patients/{pid}").status_code == 403
    assert client.get(f"/api/patients/{pid}").status_code == 403
    r = client.post(f"/patients/{pid}/break-glass", data={"reason": "Called by ambulance crew, patient unresponsive"})
    assert r.status_code == 200
    page = client.get(f"/patients/{pid}")
    assert page.status_code == 200 and "Break-glass access" in page.text
    audit = client.get("/audit?bg=1").text
    assert "Break-glass access granted" in audit


def test_referral_accept_adds_team(client):
    login_as(client, "RMG")
    with SessionLocal() as db:
        practice = db.query(m.CareTeam).filter_by(short_name="RMG").one()
        asc = db.query(m.CareTeam).filter_by(short_name="ASC").one()
        p = next(p for p in db.query(m.Patient).all()
                 if p.registered_practice_id == practice.id
                 and not any(i.team_id == asc.id and i.status == "Active" for i in p.involvements))
    r = client.post(f"/patients/{p.id}/referrals", data={"to_team_id": asc.id, "urgency": "Soon",
                                                          "reason": "Carer strain, please assess."})
    assert r.status_code == 200
    with SessionLocal() as db:
        ref = db.query(m.Referral).filter_by(patient_id=p.id, to_team_id=asc.id, status="Pending").one()
    login_as(client, "ASC")
    client.post(f"/referrals/{ref.id}/respond", data={"action": "accept", "note": "Visit booked"})
    with SessionLocal() as db:
        assert db.get(m.Referral, ref.id).status == "Accepted"
        assert any(i.team_id == asc.id and i.status == "Active" for i in db.get(m.Patient, p.id).involvements)


def test_only_receiving_team_can_respond(client):
    login_as(client, "PHARM")
    with SessionLocal() as db:
        pharm = db.query(m.CareTeam).filter_by(short_name="PHARM").one()
        ref = db.query(m.Referral).filter(m.Referral.to_team_id != pharm.id, m.Referral.status == "Pending").first()
    assert client.post(f"/referrals/{ref.id}/respond", data={"action": "accept"}).status_code == 403


def test_care_plan_and_mdt_action(client):
    login_as(client, "SPoA")
    with SessionLocal() as db:
        user = db.query(m.CareTeam).filter_by(short_name="SPoA").one().practitioners[0]
        p = next(p for p in db.query(m.Patient).all() if access_basis(db, user, p))
    client.post(f"/patients/{p.id}/careplan", data={"what_matters": "To stay at home", "status": "Agreed",
                                                     "review_date": "2027-03-01"})
    with SessionLocal() as db:
        cp = db.get(m.Patient, p.id).care_plan
        assert cp.status == "Agreed" and cp.agreed_date is not None
        meeting = db.query(m.MDTMeeting).filter_by(status="Planned").first()
    client.post(f"/mdt/{meeting.id}/cases", data={"patient_id": p.id, "reason": "Test listing"})
    with SessionLocal() as db:
        case = db.query(m.MDTCase).filter_by(meeting_id=meeting.id, patient_id=p.id).one()
        team_id = db.query(m.CareTeam).filter_by(short_name="FRT").one().id
    client.post(f"/mdt/cases/{case.id}", data={"discussion": "Discussed", "outcome": "CGA",
                                                "action_title": "Complete CGA", "action_team_id": str(team_id)})
    with SessionLocal() as db:
        assert db.query(m.Task).filter_by(patient_id=p.id, title="Complete CGA", source="MDT").count() == 1


def test_fhir_bundle(client):
    login_as(client, "SPoA")
    with SessionLocal() as db:
        user = db.query(m.CareTeam).filter_by(short_name="SPoA").one().practitioners[0]
        p = next(p for p in db.query(m.Patient).all() if access_basis(db, user, p) and p.care_plan)
    r = client.get(f"/fhir/Patient/{p.id}/$everything")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/fhir+json")
    b = r.json()
    assert b["resourceType"] == "Bundle"
    types = {e["resource"]["resourceType"] for e in b["entry"]}
    assert {"Patient", "Condition", "CareTeam", "CarePlan"} <= types
    pat = b["entry"][0]["resource"]
    assert pat["identifier"][0]["system"] == "https://fhir.nhs.uk/Id/nhs-number"
    assert is_valid_nhs_number(pat["identifier"][0]["value"])
    assert "attachment" in r.headers["content-disposition"]
    page = client.get(f"/patients/{p.id}/fhir")
    assert page.status_code == 200 and "UKCore-Patient" in page.text and "Download JSON" in page.text
    assert "View as FHIR" in client.get(f"/patients/{p.id}").text


def test_register_patient_validates_nhs_number(client):
    login_as(client, "RMG")
    with SessionLocal() as db:
        practice_id = db.query(m.CareTeam).filter_by(short_name="RMG").one().id
    base = {"given_name": "Test", "family_name": "Person", "date_of_birth": "1940-05-01", "sex": "Female",
            "registered_practice_id": practice_id, "consent_to_share": "on"}
    r = client.post("/patients", data={**base, "nhs_number": "999 000 0019"})
    assert "Modulus 11" in r.text
    r = client.post("/patients", data={**base, "nhs_number": "999 000 0018"})
    assert r.status_code == 200 and "Test PERSON" in r.text
