"""RES-15: baseline, degraded and recovered runs are retained and comparable."""
from fastapi.testclient import TestClient

from catalogue import assurance, checks
from catalogue.main import app
from conftest import failing_client
from terminology import client as tc


def test_runs_are_recorded_and_comparable():
    a = checks.run(label="baseline")
    tc.set_client(failing_client())
    try:
        b = checks.run(label="terminology stopped")
    finally:
        tc.set_client(None)
    c = checks.run(label="recovered")
    runs = {r["id"]: r for r in assurance.runs(50)}
    assert {a.history_id, b.history_id, c.history_id} <= set(runs)
    assert runs[b.history_id]["terminology_state"] == "UNAVAILABLE"
    assert runs[a.history_id]["decisions"]["NHC-DC-01"] != runs[b.history_id]["decisions"]["NHC-DC-01"]
    assert runs[c.history_id]["decisions"]["NHC-DC-01"] == runs[a.history_id]["decisions"]["NHC-DC-01"]
    with TestClient(app) as client:
        html = client.get("/history", params={"a": a.history_id, "b": b.history_id}).text
        assert "terminology stopped" in html and "UNAVAILABLE" in html
        assert client.get("/api/assessments/history").status_code == 200
