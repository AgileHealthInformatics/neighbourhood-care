"""Dependency-aware governance and isolated assessment: RES-11, RES-12, SR-12, SR-13, DO-06, DO-07."""
from fastapi.testclient import TestClient

from catalogue import checks
from catalogue import content as C
from catalogue.main import app, impact, matrix
from conftest import failing_client
from terminology import client as tc


def test_impact_traces_service_to_decisions():
    hit = {h["dc"].id: h["strength"] for h in impact("TERM")}
    assert hit["NHC-DC-05"] == "mandatory" and "NHC-DC-01" in hit and "NHC-DC-02" not in hit
    assert matrix()["rows"]["NHC-DC-09"]["EVENTS"] == "mandatory"
    with TestClient(app) as c:
        body = c.get("/api/dependencies/impact", params={"service": "TERM"}).json()
        assert any(x["decision_context"] == "NHC-DC-05" for x in body)
        deps = c.get("/api/decisions/NHC-DC-05/dependencies").json()
        assert any(s["service"] == "TERM" for q in deps["requirements"] for s in q["services"])


def test_catalogue_continues_without_terminology():  # RES-11, SR-12
    tc.set_client(failing_client())
    try:
        rep = checks.run(record=False)
    finally:
        tc.set_client(None)
    assert rep.services["TERM"]["state"] == "UNAVAILABLE"
    outcomes = {(q.context, q.requirement): q.outcome for q in rep.requirements}
    assert outcomes[("NHC-DC-01", "R1")] == "PASS"  # unrelated database check continues
    assert outcomes[("NHC-DC-01", "R3")] == "UNAVAILABLE"  # membership not established, not failed
    assert outcomes[("NHC-DC-05", "R3")] == "UNAVAILABLE"
    assert next(d for d in rep.decisions if d["id"] == "NHC-DC-01")["status"] == "Not assured"
    assert not [b for b in rep.bindings if b.nonconforming and b.impl == "NCC-DB" and "snomed" in b.path]
    assert [b for b in rep.bindings if b.status == "validity not established"]
    assert [b for b in rep.bindings if b.impl == "TERM" and b.status == "source unavailable"]


def test_failed_duplicate_assessment_cannot_improve_the_measure():  # RES-12
    base = next(q for q in checks.run(record=False).requirements if q.context == "NHC-DC-05" and q.requirement == "R2")
    tc.set_client(failing_client())
    try:
        down = next(q for q in checks.run(record=False).requirements if q.context == "NHC-DC-05" and q.requirement == "R2")
    finally:
        tc.set_client(None)
    assert down.numerator <= base.numerator and down.unknown > 0


def test_event_service_unavailable_is_not_absent():  # SR-13
    checks.EVENTS_SOURCE = lambda: None
    try:
        rep = checks.run(record=False)
    finally:
        checks.EVENTS_SOURCE = checks._events_default
    r1 = next(q for q in rep.requirements if q.context == "NHC-DC-09" and q.requirement == "R1")
    assert r1.outcome == "UNAVAILABLE" and "not as no events" in r1.detail
    checks.EVENTS_SOURCE = lambda: []
    try:
        r1 = next(q for q in checks.run(record=False).requirements if q.context == "NHC-DC-09" and q.requirement == "R1")
    finally:
        checks.EVENTS_SOURCE = checks._events_default
    assert r1.outcome == "NOT APPLICABLE"


def test_no_aggregate_compliance_score_on_overview():  # DO-06, DO-07
    with TestClient(app) as c:
        html = c.get("/").text
        assert "requirements met" not in html.lower() and "Decision operability" in html
        dec = c.get("/api/decisions/NHC-DC-05/assessment").json()
        assert dec["decision"]["blocking"] and all("outcome" in q for q in dec["requirements"])


def test_every_requirement_dependency_is_registered():
    for dc in C.DECISION_CONTEXTS:
        for q in dc.requirements:
            assert all(d in C.DEP for d in q.services), (dc.id, q.id)
