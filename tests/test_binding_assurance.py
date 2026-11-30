"""SA-01 to SA-03, SA-11, SA-12, and the automated evidence the assessments cite."""
import re

from catalogue import assurance
from catalogue import assurance_content as AC
from catalogue import content as C
from catalogue.model import Binding
from terminology import engine as E
from terminology import content as T


def test_every_binding_has_a_stable_unique_identifier():  # SA-01
    ids = [b.id for e in C.DATA_ELEMENTS for b in e.bindings]
    assert len(ids) == len(set(ids)) and all(re.fullmatch(r"NHC-BND-\d{4}", i) for i in ids)
    src = open(C.__file__).read()
    assert all(f'id="{i}"' in src for i in ids)  # literal in the registry source, not assigned by position


def test_no_binding_defaults_to_exact():  # SA-02
    assert Binding("X", "y").fidelity == "unassessed"


def test_declared_verified_and_reviewed_are_independent():  # SA-03
    ba = assurance.binding_assurance("NHC-BND-0018")
    assert (ba["declared"], ba["verification"], ba["review"]) == ("approximate", "supported", "peer-reviewed")


def test_unverified_exact_claims_can_be_listed():  # SA-11
    unverified = [bid for bid in assurance.BINDINGS if assurance.binding_assurance(bid)["unverified_exact"]]
    assert "NHC-BND-0002" in unverified and "NHC-BND-0038" in unverified
    assert "NHC-BND-0001" in unverified  # only technical evidence (check digits): not semantic verification
    assert "NHC-BND-0188" not in unverified


def test_sex_to_administrative_gender():  # SA-12
    ba = assurance.binding_assurance("NHC-BND-0018")
    by_method = {(r["a"].claimed_fidelity, r["a"].outcome) for r in ba["assessments"]}
    assert ("exact", "contradicted") in by_method and ("approximate", "supported") in by_method
    ev = [AC.EV[e] for e in AC.AS["NHC-AS-01"].evidence]
    assert {e.type for e in ev if e.result == "pass"} == {"schema inspection", "value-domain validation"}
    assert ba["declared"] == "approximate"


# Automated evidence cited by the assessments -----------------------------------------------------

def test_referral_status_round_trip_loses_state():
    vm = next(v for v in C.VALUE_MAPS if v.id == "NHC-VM-05")
    targets = {r.source: r.target for r in vm.rows}
    assert targets["Pending"] == targets["Accepted"] == "active"


def test_preferred_place_only_in_narrative():
    import json
    from fastapi.testclient import TestClient
    from app import models as m
    from app.db import SessionLocal
    from app.main import app
    from app.spr_client import care_plan_resource
    with TestClient(app), SessionLocal() as db:
        p = next(p for p in db.query(m.Patient).all() if p.care_plan and p.care_plan.preferred_place_of_death)
        res = care_plan_resource(p)
        place = p.care_plan.preferred_place_of_death
        assert place in " ".join(n["text"] for n in res["note"])
        assert place not in json.dumps({k: v for k, v in res.items() if k != "note"})


def test_icd10_map_behaves_as_registered():
    for icd, (sct, _, rel) in T.CONCEPT_MAP.items():
        m = E.translate(T.ICD10, icd, T.SNOMED, f"{T.BASE}/ConceptMap/icd10-to-snomed")["match"][0]
        assert m["concept"]["code"] == sct and m["equivalence"] == T._R4[rel]
    assert sum(1 for v in T.CONCEPT_MAP.values() if v[2] != "equivalent") == 3


def test_local_map_behaves_as_registered():
    url = f"{T.BASE}/ConceptMap/riverside-general-to-snomed"
    assert E.translate(T.LOCAL_DX, "RGH-DX-0457", T.SNOMED, url)["match"][0]["equivalence"] == "equivalent"
    assert not E.translate(T.LOCAL_DX, "RGH-DX-0112", T.SNOMED, url)["result"]
    assert not E.translate(T.LOCAL_DX, "RGH-DX-0890", T.SNOMED, url)["result"]
