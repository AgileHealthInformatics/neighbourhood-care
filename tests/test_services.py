"""Terminology service, event notification service, SPR persistence and the end-to-end event journey."""
import pytest
from fastapi.testclient import TestClient

import events.main as events_service
from app import events_client, models as m, spr_client
from app.db import SessionLocal
from app.main import app as ncc_app
from catalogue import checks
from spr import main as spr_main
from spr import publisher, store
from terminology import client as term_client
from terminology import content as T
from terminology import engine as E
from terminology.main import app as term_app

TOKEN = events_client.TOKEN


# --------------------------------------------------------------------------- terminology

def test_every_snomed_identifier_is_valid():
    assert [c for c in T.SNOMED_CONCEPTS if not checks.sctid_ok(c)] == []


def test_subsumption_and_classification():
    assert E.subsumes(T.SNOMED, "59621000", "38341003") == "subsumed-by"
    assert E.subsumes(T.SNOMED, "709044004", "433144002") == "subsumes"
    assert E.subsumes(T.SNOMED, "84114007", "44054006") == "not-subsumed"
    assert E.classify("49436004") == "CVD"
    assert E.classify("26929004") == "Dementia"  # not Mental health: excluded from that value set
    assert E.classify("709044004") == "Other"


def test_concept_maps():
    t = E.translate(T.ICD10, "I48.9", T.SNOMED)
    assert t["result"] and t["match"][0]["equivalence"] == "narrower" and t["match"][0]["concept"]["code"] == "49436004"
    assert E.translate(T.LOCAL_DX, "RGH-DX-0457", T.SNOMED)["result"]
    unmatched = E.translate(T.LOCAL_DX, "RGH-DX-0890", T.SNOMED)
    assert not unmatched["result"] and unmatched["match"][0]["equivalence"] == "unmatched"


def test_terminology_api_and_remote_client():
    with TestClient(term_app) as c:
        term_client.set_client(c)
        try:
            # Changed expectation (semantic assurance iteration): operations return a typed TerminologyResult that
            # separates whether the operation completed (status) from what the terminology said (value).
            assert term_client.subsumes("59621000", "38341003").value == "subsumed-by"
            tr = term_client.translate(T.ICD10, "E11.9")
            assert tr.ok and tr.source == "live" and tr.value["match"][0]["concept"]["code"] == "44054006"
            assert tr.release == T.RELEASE
            assert term_client.classify("13645005").value == "COPD"
            assert term_client.validate_code(T.SNOMED, "44054006").value["result"]
            assert not term_client.validate_code(T.SNOMED, "123456789").value["result"]
            for path in ["/", "/hierarchy", "/valueset/condition-group-mental-health", "/conceptmap/icd10-to-snomed",
                         "/fhir/metadata", "/fhir/ValueSet/$expand?url=" + T.BASE + "/ValueSet/condition-group-cvd"]:
                assert c.get(path).status_code == 200, path
            assert c.get("/fhir/CodeSystem/$lookup", params={"system": T.SNOMED, "code": "nope"}).status_code == 404
        finally:
            term_client.set_client(None)


# --------------------------------------------------------------------------- event service

def _event(eid, nhs="9990000018", practice="Riverside Medical Group", etype="hospital-admission"):
    return {"specversion": "1.0", "id": eid, "type": etype, "source": "test", "time": "2026-11-29T08:00:00+00:00",
            "data": {"nhs_number": nhs}, "filtering": {"nhs_number": nhs, "registered_practice": practice}}


def test_event_service_rules():
    sent = []
    events_service.SEND = lambda endpoint, token, env: (sent.append(env) or 200)
    with TestClient(events_service.app) as c:
        key = {"X-Publisher-Key": "local-dev-publisher-key"}
        assert c.post("/subscriptions", json={"subscriber": "rogue", "event_type": "hospital-admission",
                                              "endpoint": "http://x", "token": "t"}).status_code == 403
        c.post("/subscriptions", json={"subscriber": "ncc", "event_type": "hospital-discharge",
                                       "criteria": {"registered_practice": ["Riverside Medical Group"]},
                                       "endpoint": "http://x", "token": "t"})
        assert c.post("/events", json=_event("t1", etype="hospital-discharge"), headers=key).json()["deliveries"] == 1
        assert "filtering" not in sent[-1]  # removed before delivery
        assert c.post("/events", json=_event("t1", etype="hospital-discharge"), headers=key).json()["status"] == "duplicate"
        assert c.post("/events", json=_event("t2", practice="Elsewhere", etype="hospital-discharge"), headers=key).json()["deliveries"] == 0
        assert c.post("/events", json=_event("t3", nhs="9990000019"), headers=key).status_code == 400
        assert c.post("/events", json=_event("t4"), headers={"X-Publisher-Key": "wrong"}).status_code == 401
        events_service.SEND, events_service.RETRY_DELAY = (lambda *a: 503), 0
        c.post("/events", json=_event("t5", etype="hospital-discharge"), headers=key)
        d = next(e for e in c.get("/events").json() if e["id"] == "t5")["_deliveries"][0]
        assert d["status"] == "failed" and d["attempts"] == events_service.MAX_ATTEMPTS
        assert c.get("/").status_code == 200


# --------------------------------------------------------------------------- SPR persistence

def test_spr_care_plans_survive_restart():
    with TestClient(spr_main.app):
        nhs = sorted(spr_main.STORE)[0]
        plan = {"resourceType": "CarePlan", "id": f"pcsp-{nhs}", "status": "active", "intent": "plan",
                "subject": {"identifier": {"value": nhs}}, "meta": {"versionId": "4"}}
        store.save_careplan(nhs, plan)
        spr_main.CAREPLANS.clear()  # simulate a restart losing memory
        spr_main.load()
        assert spr_main.CAREPLANS[nhs]["meta"]["versionId"] == "4"
        spr_main.CAREPLANS.pop(nhs)
        store.clear()


# --------------------------------------------------------------------------- end to end

@pytest.fixture()
def wired():
    """SPR -> event service -> neighbourhood app, all in-process."""
    with TestClient(events_service.app) as ev, TestClient(spr_main.app) as spr, TestClient(ncc_app) as ncc:
        events_service.SEND = lambda endpoint, token, env: ncc.post(
            "/events/inbox", json=env, headers={"X-Subscription-Token": token}).status_code
        events_service.RETRY_DELAY = 0
        publisher.set_client(ev)
        events_client.set_client(ev)
        spr_client.set_client(spr)
        with SessionLocal() as db:
            practices = [t.name for t in db.query(m.CareTeam).filter_by(team_type="GP practice")]
        events_client.subscribe(practices, attempts=1)
        yield ev, spr, ncc
        publisher.set_client(None)
        events_client.set_client(None)
        spr_client.set_client(None)


def _patient_with_lead():
    with SessionLocal() as db:
        p = next(p for p in db.query(m.Patient).all() if p.lead_practitioner_id and p.nhs_number in spr_main.STORE)
        return p.id, p.nhs_number, p.nel_admissions_12m


def test_hospital_admission_becomes_action(wired):
    ev, spr, ncc = wired
    assert events_client.STATUS["registered_at"] and len(events_client.STATUS["subscriptions"]) == 3
    pid, nhs, before = _patient_with_lead()
    r = spr.post("/console/hospital-event", data={"nhs": nhs, "event": "admission", "reason": "Fall at home"})
    assert "published" in r.text.lower()
    with SessionLocal() as db:
        row = db.query(m.EventInbox).filter_by(nhs_number=nhs, event_type="hospital-admission").order_by(m.EventInbox.id.desc()).first()
        # Changed expectation: creating a task is assignment, not completion of the action ("Actioned" before).
        assert row and row.status == "Assigned" and row.task_id and row.assigned_at
        p = db.get(m.Patient, pid)
        assert p.nel_admissions_12m == before + 1
        assert any(t.source == "Event" and t.title.startswith("Admitted to hospital") for t in p.tasks)
    # The encounter is now in the SPR, and survives a restart.
    assert any(e["status"] == "in-progress" for e in spr_main.STORE[nhs]["Encounter"])
    spr.post("/console/hospital-event", data={"nhs": nhs, "event": "discharge"})
    with SessionLocal() as db:
        assert db.query(m.EventInbox).filter_by(nhs_number=nhs, event_type="hospital-discharge").count() >= 1
    # The catalogue sees the events and measures the decision context.
    checks.EVENTS_SOURCE = lambda: ev.get("/events").json()
    try:
        rep = checks.run()
        assert [b for b in rep.bindings if b.impl == "EVENTS" and b.status == "ok"]
        dc9 = {q.requirement: q for q in rep.requirements if q.context == "NHC-DC-09"}
        assert dc9["R1"].outcome == "PASS" and dc9["R2"].outcome == "PASS" and dc9["R3"].outcome == "PASS"
        assert dc9["R5"].outcome in ("NOT APPLICABLE", "PASS")
    finally:
        checks.EVENTS_SOURCE = checks._events_default


def test_patient_contribution_creates_task(wired):
    ev, spr, ncc = wired
    pid, nhs, _ = _patient_with_lead()
    spr.post(f"/patient-view/{nhs}/what-matters", data={"text": "I want to go to my grandson's wedding"})
    with SessionLocal() as db:
        assert any(t.source == "Event" and "what matters" in t.title for t in db.get(m.Patient, pid).tasks)


def test_inbox_rules(wired):
    ev, spr, ncc = wired
    assert ncc.post("/events/inbox", json=_event("x1"), headers={"X-Subscription-Token": "wrong"}).status_code == 401
    r = ncc.post("/events/inbox", json=_event("x2", nhs="9990000026"), headers={"X-Subscription-Token": TOKEN}).json()
    assert r["status"] in ("Not on caseload", "Assigned")
    assert ncc.post("/events/inbox", json=_event("x2", nhs="9990000026"), headers={"X-Subscription-Token": TOKEN}).json()["status"] == "duplicate"
    ncc.cookies.clear()
    with SessionLocal() as db:
        uid = db.query(m.CareTeam).filter_by(short_name="SPoA").one().practitioners[0].id
    ncc.post("/login", data={"practitioner_id": uid})
    assert ncc.get("/events").status_code == 200 and ncc.get("/api/events").status_code == 200
