"""The metadata catalogue: registry integrity, conformance engine and pages."""
import csv
import io

import pytest
from fastapi.testclient import TestClient

from catalogue import checks
from catalogue import content as C
from catalogue.main import ELS, app
from catalogue.model import FIDELITY, LAYERS, STATUSES


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_identifiers_unique():
    for items in (C.DATA_ELEMENTS, C.VALUE_DOMAINS, C.DATA_ELEMENT_CONCEPTS, C.OBJECT_CLASSES, C.VALUE_MAPS,
                  C.DECISION_CONTEXTS, C.ISSUES):
        ids = [i.id for i in items]
        assert len(ids) == len(set(ids))


def test_registry_references_resolve():
    vds = {v.id for v in C.VALUE_DOMAINS}
    decs = {d.id for d in C.DATA_ELEMENT_CONCEPTS}
    impls = {i.id for i in C.IMPLEMENTATIONS}
    maps = {m.id for m in C.VALUE_MAPS}
    for e in C.DATA_ELEMENTS:
        assert e.vd in vds and e.dec in decs, e.id
        assert e.layer in LAYERS and e.status in STATUSES, e.id
        assert all(d in ELS for d in e.derived_from), e.id
        assert not e.superseded_by or e.superseded_by in ELS
        for b in e.bindings:
            assert b.impl in impls and b.fidelity in FIDELITY, (e.id, b.path)
            assert b.vd in (None, "") or b.vd in vds, (e.id, b.path)
            assert not b.value_map or b.value_map in maps
    for m in C.VALUE_MAPS:
        assert m.source_vd in vds and m.target_vd in vds
    for dc in C.DECISION_CONTEXTS:
        for x in dc.inputs + dc.outputs + [y for q in dc.requirements for y in q.elements]:
            assert x in ELS, (dc.id, x)
        for q in dc.requirements:
            assert not q.measure or q.measure in checks.MEASURES
    for i in C.ISSUES:
        assert all(x in ELS for x in i.elements), i.id


def test_check_digit_algorithms():
    assert checks.sctid_ok("44054006") and not checks.sctid_ok("44054007")
    assert checks.loinc_ok("4548-4") and not checks.loinc_ok("4548-5")
    assert checks.nhs_ok("9990000018") and not checks.nhs_ok("9990000019")


def test_resolver_filters_by_system():
    res = {"code": {"coding": [{"system": "http://snomed.info/sct", "code": "1"}, {"system": "x.y", "code": "2"}]}}
    assert checks.resolve(res, "code.coding[system=http://snomed.info/sct].code") == ["1"]
    assert checks.resolve(res, "code.coding.code") == ["1", "2"]


def test_conformance_run():
    r = checks.run()
    assert not r.schema["orphan_bindings"], "every NCC-DB binding must name a real column"
    assert r.schema["coverage"] >= 90
    assert not [b for b in r.bindings if b.status == "missing"]
    # The FHIR export must only use valid goal achievement codes (the catalogue caught 'not-attempted').
    goal = [b for b in r.bindings if b.path.endswith("achievementStatus.coding.code")]
    assert goal and all(b.status == "ok" for b in goal)
    # Known, deliberate findings are detected.
    kinds = {i["kind"] for i in r.issues}
    assert {"Superseded in use", "Registered, not implemented", "Undocumented data"} <= kinds
    unmet = {(q.context, q.requirement) for q in r.requirements if q.met is False}
    assert ("NHC-DC-05", "R1") in unmet and ("NHC-DC-08", "R1") in unmet


@pytest.mark.parametrize("path", ["/", "/elements", "/elements?impl=SPR&fidelity=text", "/elements/NHC-DE-0015",
                                  "/elements/NHC-DE-0005", "/concepts", "/value-domains", "/value-domains/NHC-VD-017",
                                  "/value-maps/NHC-VM-07", "/contexts", "/contexts/NHC-DC-05", "/alignment?shared=1",
                                  "/conformance", "/issues", "/exports", "/api/elements", "/api/conformance"])
def test_pages(client, path):
    assert client.get(path).status_code == 200


def test_every_element_page_renders(client):
    for e in C.DATA_ELEMENTS:
        assert client.get(f"/elements/{e.id}").status_code == 200, e.id


def test_exports(client):
    j = client.get("/export/catalogue.json").json()
    assert len(j["data_elements"]) == len(C.DATA_ELEMENTS) and "conformance" in j
    rows = list(csv.reader(io.StringIO(client.get("/export/data-elements.csv").text)))
    assert len(rows) == len(C.DATA_ELEMENTS) + 1
    sparx = list(csv.DictReader(io.StringIO(client.get("/export/sparx-ea.csv").text)))
    assert {r["Stereotype"] for r in sparx} == {"ObjectClass", "ValueDomain", "DataElement"}
    assert client.get("/elements/NHC-DE-9999").status_code == 404
