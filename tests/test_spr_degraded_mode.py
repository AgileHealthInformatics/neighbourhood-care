"""RES-01, SR-02, SR-14: original SPR information survives terminology failure; mapping provenance is kept apart."""
from fastapi.testclient import TestClient

from conftest import failing_client
from spr import main as spr_main
from spr.data import LOCAL_DX, SRC
from terminology import client as tc

H = {"X-SPR-Role-Tier": "clinical", "X-SPR-Legitimate-Relationship": "Care team member", "X-SPR-User": "t"}


def _with_local_code():
    for nhs, rec in spr_main.STORE.items():
        if any(c["code"]["coding"][0]["system"] == LOCAL_DX for c in rec["Condition"]):
            return nhs
    raise AssertionError


def test_summary_survives_terminology_outage():  # RES-01, SR-02
    with TestClient(spr_main.app) as spr:
        nhs = _with_local_code()
        tc.set_client(failing_client())
        try:
            r = spr.get("/fhir/Patient/$summary", params={"identifier": nhs}, headers=H)
            assert r.status_code == 200
            conds = [e["resource"] for e in r.json()["entry"] if e["resource"]["resourceType"] == "Condition"]
            original = spr_main.STORE[nhs]["Condition"]
            assert len(conds) == len(original)
            for got, src in zip(sorted(conds, key=lambda x: x["id"]), sorted(original, key=lambda x: x["id"])):
                assert got["code"]["coding"][0] == src["code"]["coding"][0] and got["meta"]["source"] == src["meta"]["source"]
            local = next(c for c in conds if c["code"]["coding"][0]["system"] == LOCAL_DX)
            tags = {t["code"] for t in local["meta"]["tag"]}
            assert {"terminology-unavailable", "translation-not-assessed", "duplicate-status-unknown"} <= tags
            assert "unmapped-local-code" not in tags  # failure to assess is not a finding of no mapping
            assert spr_main.duplicate_of(local) == "unknown"
        finally:
            tc.set_client(None)


def test_mapping_is_recorded_separately_with_provenance():
    rec = spr_main.STORE[_with_local_code()]
    gp = {c["code"]["coding"][0]["code"] for c in rec["Condition"] if c["meta"]["source"] == SRC + "gp-connect"}
    for c in rec["Condition"]:
        a = spr_main.annotate_condition(c, gp)
        assert a["code"]["coding"] == c["code"]["coding"]  # original CodeableConcept untouched
        mp = spr_main.mapping_of(a)
        if mp:
            assert mp["conceptMap"].endswith("|1.0.0") and mp["equivalence"] and mp["release"] == "2026.1"
            assert mp["source"]["code"] == c["code"]["coding"][0]["code"]


def test_condition_read_requires_relationship():
    with TestClient(spr_main.app) as spr:
        rid = spr_main.STORE[_with_local_code()]["Condition"][0]["id"]
        assert spr.get(f"/fhir/Condition/{rid}", headers={"X-SPR-Role-Tier": "clinical"}).status_code == 403
        assert spr.get(f"/fhir/Condition/{rid}", headers=H).status_code == 200
        assert spr.get(f"/fhir/Condition/{rid}", headers={**H, "X-SPR-Role-Tier": "support"}).status_code == 403
