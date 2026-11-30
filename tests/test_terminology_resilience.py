"""RES-02 to RES-08: the absence of semantic evidence is never represented as evidence of semantic absence."""
import time

import httpx

from conftest import failing_client
from terminology import client as tc
from terminology import content as T

LOCAL_MAP = f"{T.BASE}/ConceptMap/riverside-general-to-snomed"


def test_failed_validation_is_not_an_invalid_code():  # RES-02
    tc.set_client(failing_client())
    try:
        r = tc.validate_code(T.SNOMED, "44054006")
        assert r.status == tc.UNAVAILABLE and r.value is None and not r.ok
    finally:
        tc.set_client(None)


def test_failed_translation_is_not_an_absent_mapping(term_live):  # RES-03, SR-05
    term_live.post("/demo/faults", json={"operation": "translate", "mode": "http500"})
    r = tc.translate(T.LOCAL_DX, "RGH-DX-0457", T.SNOMED, LOCAL_MAP)
    assert r.status == tc.UNAVAILABLE and r.value is None and r.error_code == "UNAVAILABLE"
    term_live.post("/demo/faults", json={"operation": "translate", "mode": "normal"})
    absent = tc.translate(T.LOCAL_DX, "RGH-DX-0890", T.SNOMED, LOCAL_MAP)
    assert absent.ok and absent.value["result"] is False  # an established absence, from a completed operation


def test_failed_subsumption_is_not_a_negative_relationship():  # RES-04, SR-06
    tc.set_client(failing_client(httpx.ReadTimeout))
    try:
        r = tc.subsumes("49436004", "56265001")
        assert r.status == tc.TIMEOUT_ and r.value is None
        assert r.value != "not-subsumed"
    finally:
        tc.set_client(None)


def test_failed_classification_has_no_default_category(term_live):  # RES-05, SR-07
    term_live.post("/demo/faults", json={"operation": "validate", "mode": "unavailable"})
    r = tc.classify("230690007")
    assert not r.ok and r.value is None and "No default category" in r.message
    term_live.post("/demo/faults", json={"operation": "validate", "mode": "normal"})
    assert tc.classify("709044004").value == "Other"  # only when every membership check completed


def test_malformed_response_is_rejected(term_live):  # SR-11
    term_live.post("/demo/faults", json={"operation": "all", "mode": "malformed"})
    r = tc.validate_code(T.SNOMED, "13645005")
    assert r.status == tc.INVALID and r.value is None


def test_failed_expansion_is_not_an_empty_value_set(term_live):
    term_live.post("/demo/faults", json={"operation": "expand", "mode": "http500"})
    r = tc.expand_total(f"{T.BASE}/ValueSet/condition-group-cvd")
    assert not r.ok and r.value is None


def test_missing_resource_is_distinct_from_unavailable(term_live):
    assert tc.read("ConceptMap", "does-not-exist").ok and tc.read("ConceptMap", "does-not-exist").value is None
    tc.set_client(failing_client())
    try:
        assert tc.read("ConceptMap", "icd10-to-snomed").status == tc.UNAVAILABLE
    finally:
        tc.set_client(None)


def test_cached_evidence_shows_age_and_provenance(term_live):  # RES-07, SR-03
    live = tc.translate(T.LOCAL_DX, "RGH-DX-0457", T.SNOMED, LOCAL_MAP)
    assert live.source == "live" and live.concept_map_version == "1.0.0"
    term_live.post("/demo/faults", json={"operation": "all", "mode": "http500"})
    cached = tc.translate(T.LOCAL_DX, "RGH-DX-0457", T.SNOMED, LOCAL_MAP)
    assert cached.ok and cached.cached and cached.cache_age_seconds is not None
    assert cached.release == "2026.1" and cached.concept_map_version == "1.0.0" and cached.error_code == "UNAVAILABLE"
    new_code = tc.translate(T.LOCAL_DX, "RGH-DX-0112", T.SNOMED, LOCAL_MAP)
    assert new_code.status == tc.UNAVAILABLE  # a new code with no approved cached result


def test_expired_evidence_cannot_authorise(term_live):  # RES-08, SR-04
    tc.translate(T.LOCAL_DX, "RGH-DX-0457", T.SNOMED, LOCAL_MAP)
    tc.set_max_age("translate", 0)
    time.sleep(1.1)
    term_live.post("/demo/faults", json={"operation": "all", "mode": "http500"})
    r = tc.translate(T.LOCAL_DX, "RGH-DX-0457", T.SNOMED, LOCAL_MAP)
    assert r.status == tc.STALE and not r.ok and r.value is not None  # displayable, not usable


def test_health_is_not_content_availability(term_live):
    term_live.post("/demo/faults", json={"operation": "translate", "mode": "http500"})
    assert term_live.get("/healthz").status_code == 200
    p = tc.probe()
    assert p["health"] and p["state"] == "DEGRADED"


def test_circuit_fails_fast_after_a_connection_failure():
    calls = []

    def handler(request):
        calls.append(request.url.path)
        raise httpx.ConnectError("down", request=request)
    tc.set_client(httpx.Client(transport=httpx.MockTransport(handler), base_url="http://t"))
    try:
        tc.subsumes("1", "2")
        tc.subsumes("3", "4")
        tc.validate_code(T.SNOMED, "5")
        assert len(calls) == 1  # later operations were not attempted while the circuit was open
    finally:
        tc.set_client(None)
