"""Event lifecycle: assignment, acknowledgement, completion with an outcome, and escalation."""
from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from app import events_client, models as m
from app.db import SessionLocal
from app.main import app, escalate_overdue

TOKEN = events_client.TOKEN


def _event(eid, nhs):
    return {"specversion": "1.0", "id": eid, "type": "hospital-admission", "source": "test",
            "time": datetime.now().isoformat(), "data": {"nhs_number": nhs}}


def test_lifecycle_and_escalation():
    with TestClient(app) as c, SessionLocal() as db:
        p = next(p for p in db.query(m.Patient).all() if p.lead_practitioner_id)
        lead = p.lead_practitioner
        assert c.post("/events/inbox", json=_event("acc-1", p.nhs_number), headers={"X-Subscription-Token": TOKEN}).json()["status"] == "Assigned"
        c.post("/login", data={"practitioner_id": lead.id})
        row = db.query(m.EventInbox).filter_by(event_id="acc-1").one()
        tid = row.task_id
        r = c.post(f"/tasks/{tid}/complete", data={"outcome": ""})
        assert "Record what was done" in r.text  # completion needs an outcome
        c.post(f"/tasks/{tid}/acknowledge")
        db.expire_all()
        assert db.get(m.EventInbox, row.id).status == "Acknowledged"
        c.post(f"/tasks/{tid}/complete", data={"outcome": "Spoke to the ward; discharge plan agreed"})
        db.expire_all()
        ev = db.get(m.EventInbox, row.id)
        assert ev.status == "Completed" and ev.task.outcome.startswith("Spoke")
        # An assigned event not acknowledged within a day is escalated
        c.post("/events/inbox", json=_event("acc-2", p.nhs_number), headers={"X-Subscription-Token": TOKEN})
        late = db.query(m.EventInbox).filter_by(event_id="acc-2").one()
        late.assigned_at = datetime.now() - timedelta(days=2)
        db.commit()
        assert escalate_overdue(db) >= 1
        db.commit()
        assert db.get(m.EventInbox, late.id).status == "Escalated"
        assert "Escalated" in c.get("/events").text


def test_catalogue_separates_assignment_acknowledgement_and_completion():
    from catalogue import checks
    rep = checks.run(record=False)
    dc9 = {q.requirement: q for q in rep.requirements if q.context == "NHC-DC-09"}
    assert dc9["R3"].text.startswith("A task is assigned") and dc9["R4"].criticality == "conditional"
    assert dc9["R6"].text.startswith("Notification latency")
