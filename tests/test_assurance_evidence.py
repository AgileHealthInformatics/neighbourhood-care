"""SA-04 to SA-09: inspectable evidence, contradictions retained, review history and separation of duties."""
from fastapi.testclient import TestClient

from catalogue import assurance
from catalogue import assurance_content as AC
from catalogue.main import app


def test_evidence_is_inspectable():  # SA-04
    with TestClient(app) as c:
        body = c.get("/api/bindings/NHC-BND-0018/assessments").json()
        assert body["binding"]["declared_fidelity"] == "approximate"
        a = next(x for x in body["assessments"] if x["id"] == "NHC-AS-01")
        assert {e["id"] for e in a["evidence_records"]} == {"NHC-EV-01", "NHC-EV-02", "NHC-EV-03"}
        assert "Technically valid" in c.get("/bindings/NHC-BND-0018").text


def test_technical_conformance_alone_is_not_verification():  # SA-05
    ba = assurance.binding_assurance("NHC-BND-0001")
    assert ba["technical_only"] and ba["verification"] == "not tested"


def test_contradiction_does_not_overwrite_the_claim():  # SA-06
    assert AC.AS["NHC-AS-02"].outcome == "contradicted"
    assert assurance.BINDINGS["NHC-BND-0018"][1].fidelity == "approximate"
    assert AC.AS["NHC-AS-10"].outcome == "contradicted" and AC.AS["NHC-AS-11"].outcome == "supported"  # history kept


def test_review_history_is_retained():  # SA-07
    before = len(assurance.all_reviews())
    ok, _ = assurance.add_review("NHC-AS-05", "NHC-AP-04", "accept", "Narrative only, as declared.")
    assert ok and len(assurance.all_reviews()) == before + 1


def test_assessor_cannot_review_own_work():  # SA-08
    ok, msg = assurance.add_review("NHC-AS-01", "NHC-AP-03", "accept", "Looks right to me.")
    assert not ok and "own work" in msg
    ok, msg = assurance.add_review("NHC-AS-12", "NHC-AP-01", "accept", "I declared it, so approve.")
    assert not ok and "own claim" in msg


def test_simulated_reviewers_never_make_independent_review():  # SA-09
    assurance.add_review("NHC-AS-13", "NHC-AP-05", "accept", "Approve as a synthetic approver.")
    assert assurance.review_status("NHC-AS-13") == "peer-reviewed"
    assert all(p.simulated for p in AC.PARTICIPANTS if p.id != "NHC-AP-90")
    with TestClient(app) as c:
        assert "simulated separation of duties" in c.get("/reviews").text.lower()
