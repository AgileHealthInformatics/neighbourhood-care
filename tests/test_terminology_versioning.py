"""RES-06 and RES-14, SR-10: version-aware evidence and change impact."""
from catalogue import assurance
from terminology import client as tc
from terminology import content as T

LOCAL_MAP = f"{T.BASE}/ConceptMap/riverside-general-to-snomed"


def test_two_releases_differ_only_where_declared():
    T.set_release("2026.2")
    try:
        assert T.LOCAL_MAP["RGH-DX-0457"][2] == "inexact" and T.LOCAL_MAP["RGH-DX-0112"][0] == "1912002"
        assert "1912002" in T.SNOMED_CONCEPTS
    finally:
        T.set_release("2026.1")
    assert T.LOCAL_MAP["RGH-DX-0457"][2] == "equivalent" and "1912002" not in T.SNOMED_CONCEPTS


def test_cache_is_keyed_by_release(term_live):  # RES-06
    tc.translate(T.LOCAL_DX, "RGH-DX-0457", T.SNOMED, LOCAL_MAP)
    term_live.post("/demo/release", json={"release": "2026.2"})
    r = tc.translate(T.LOCAL_DX, "RGH-DX-0457", T.SNOMED, LOCAL_MAP)
    assert r.release == "2026.2" and r.concept_map_version == "2.0.0" and r.value["match"][0]["equivalence"] == "inexact"
    assert set(tc.cache_stats()["releases"]) == {"2026.1", "2026.2"}
    # Evidence from the old release is never used for the new one
    tc.STATE["known_release"] = "2026.3"
    term_live.post("/demo/faults", json={"operation": "all", "mode": "http500"})
    assert tc.translate(T.LOCAL_DX, "RGH-DX-0457", T.SNOMED, LOCAL_MAP).status == tc.VERSION_MISMATCH


def test_release_change_invalidates_assessments(term_live):  # RES-14, SA-10
    v1 = assurance._versions_now()
    assert assurance.validity("NHC-AS-07", v1)["state"] == "valid"
    term_live.post("/demo/release", json={"release": "2026.2"})
    v2 = assurance._versions_now()
    st = assurance.validity("NHC-AS-07", v2)
    assert st["state"] == "invalidated" and "2.0.0" in st["broken"][0]
    ba = assurance.binding_assurance("NHC-BND-0054", versions=v2)
    assert ba["invalidated"] and ba["verification"] == "not tested"
    assert assurance.validity("NHC-AS-06", v2)["state"] == "valid"  # the ICD-10 map did not change
