"""Neighbourhood Health Metadata Catalogue: an ISO/IEC 11179-style registry describing the
data held by the Neighbourhood Care Coordinator and the Single Patient Record, with
conformance checks against the live implementations."""
from __future__ import annotations

import csv
import io
import json
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from . import checks
from . import content as C
from .model import EQUIVALENCE, FIDELITY, LAYERS, STATUSES

STATE: dict = {"report": None}

ELS = {e.id: e for e in C.DATA_ELEMENTS}
VDS = {v.id: v for v in C.VALUE_DOMAINS}
DECS = {d.id: d for d in C.DATA_ELEMENT_CONCEPTS}
OCS = {o.id: o for o in C.OBJECT_CLASSES}
IMPLS = {i.id: i for i in C.IMPLEMENTATIONS}
VMS = {v.id: v for v in C.VALUE_MAPS}
DCS = {d.id: d for d in C.DECISION_CONTEXTS}


def report() -> checks.Report:
    if STATE["report"] is None:
        STATE["report"] = checks.run()
    return STATE["report"]


@asynccontextmanager
async def lifespan(_: FastAPI):
    report()
    yield


app = FastAPI(title=C.REGISTRY_NAME, version="0.1.0", lifespan=lifespan,
              description="ISO/IEC 11179-style metadata registry for the neighbourhood application and the simulated SPR.")
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
templates.env.globals.update(ELS=ELS, VDS=VDS, DECS=DECS, OCS=OCS, IMPLS=IMPLS, VMS=VMS, DCS=DCS, C=C,
                             FIDELITY=FIDELITY, LAYERS=LAYERS, STATUSES=STATUSES, EQUIVALENCE=EQUIVALENCE)


def render(request: Request, name: str, **ctx):
    r = report()
    by_binding = {(b.de, b.impl, b.path): b for b in r.bindings}
    issues_by_el: dict[str, list] = {}
    for i in r.issues:
        for e in i["elements"]:
            issues_by_el.setdefault(e, []).append(i)
    return templates.TemplateResponse(request, name, {"r": r, "by_binding": by_binding, "issues_by_el": issues_by_el,
                                                      "msg": request.query_params.get("msg"), **ctx})


def contexts_using(de_id: str) -> list:
    return [dc for dc in C.DECISION_CONTEXTS if de_id in dc.inputs or de_id in dc.outputs
            or any(de_id in q.elements for q in dc.requirements)]


templates.env.globals["contexts_using"] = contexts_using


# --------------------------------------------------------------------------- pages

@app.get("/healthz", include_in_schema=False)
def healthz():
    return {"status": "ok", "elements": len(C.DATA_ELEMENTS)}


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def home(request: Request):
    r = report()
    matrix = {(l, s): 0 for l in LAYERS for s in STATUSES}
    for e in C.DATA_ELEMENTS:
        matrix[(e.layer, e.status)] += 1
    fidelity = {f: sum(1 for e in C.DATA_ELEMENTS for b in e.bindings if b.fidelity == f) for f in FIDELITY}
    measured = [q for q in r.requirements if q.met is not None]
    return render(request, "home.html", active="home", matrix=matrix, fidelity=fidelity,
                  req_met=sum(1 for q in measured if q.met), req_total=len(measured))


@app.get("/elements", response_class=HTMLResponse, include_in_schema=False)
def elements(request: Request, q: str = "", oc: str = "", layer: str = "", status: str = "", impl: str = "",
             fidelity: str = ""):
    items = []
    for e in C.DATA_ELEMENTS:
        if q and q.lower() not in (e.name + e.definition + e.id).lower():
            continue
        if oc and DECS[e.dec].object_class != oc:
            continue
        if layer and e.layer != layer:
            continue
        if status and e.status != status:
            continue
        if impl and not any(b.impl == impl for b in e.bindings):
            continue
        if fidelity and not any(b.fidelity == fidelity for b in e.bindings):
            continue
        items.append(e)
    return render(request, "elements.html", active="elements", items=items,
                  f={"q": q, "oc": oc, "layer": layer, "status": status, "impl": impl, "fidelity": fidelity})


@app.get("/elements/{eid}", response_class=HTMLResponse, include_in_schema=False)
def element(eid: str, request: Request):
    if eid not in ELS:
        raise HTTPException(404, "Unknown data element")
    e = ELS[eid]
    siblings = [x for x in C.DATA_ELEMENTS if x.dec == e.dec and x.id != e.id]
    used_by = [x for x in C.DATA_ELEMENTS if e.id in x.derived_from]
    maps = [VMS[m] for m in dict.fromkeys(b.value_map for b in e.bindings if b.value_map)]
    return render(request, "element.html", active="elements", e=e, siblings=siblings, used_by=used_by, maps=maps)


@app.get("/concepts", response_class=HTMLResponse, include_in_schema=False)
def concepts(request: Request):
    groups = []
    for oc in C.OBJECT_CLASSES:
        decs = [d for d in C.DATA_ELEMENT_CONCEPTS if d.object_class == oc.id]
        groups.append((oc, [(d, [e for e in C.DATA_ELEMENTS if e.dec == d.id]) for d in decs]))
    return render(request, "concepts.html", active="concepts", groups=groups)


@app.get("/value-domains", response_class=HTMLResponse, include_in_schema=False)
def value_domains(request: Request):
    usage = {v.id: [e for e in C.DATA_ELEMENTS if e.vd == v.id] for v in C.VALUE_DOMAINS}
    return render(request, "value_domains.html", active="vds", usage=usage)


@app.get("/value-domains/{vid}", response_class=HTMLResponse, include_in_schema=False)
def value_domain(vid: str, request: Request):
    if vid not in VDS:
        raise HTTPException(404)
    v = VDS[vid]
    used = [e for e in C.DATA_ELEMENTS if e.vd == vid]
    checked = [b for b in report().bindings if b.checked_against == vid]
    maps = [m for m in C.VALUE_MAPS if vid in (m.source_vd, m.target_vd)]
    return render(request, "value_domain.html", active="vds", v=v, used=used, checked=checked, maps=maps)


@app.get("/value-maps/{mid}", response_class=HTMLResponse, include_in_schema=False)
def value_map(mid: str, request: Request):
    if mid not in VMS:
        raise HTTPException(404)
    m = VMS[mid]
    used = [(e, b) for e in C.DATA_ELEMENTS for b in e.bindings if b.value_map == mid]
    return render(request, "value_map.html", active="vds", m=m, used=used)


@app.get("/contexts", response_class=HTMLResponse, include_in_schema=False)
def contexts(request: Request):
    return render(request, "contexts.html", active="contexts")


@app.get("/contexts/{cid}", response_class=HTMLResponse, include_in_schema=False)
def context(cid: str, request: Request):
    if cid not in DCS:
        raise HTTPException(404)
    return render(request, "context.html", active="contexts", dc=DCS[cid])


@app.get("/alignment", response_class=HTMLResponse, include_in_schema=False)
def alignment(request: Request, oc: str = "", shared: str = ""):
    rows = []
    for e in C.DATA_ELEMENTS:
        if oc and DECS[e.dec].object_class != oc:
            continue
        impls = {b.impl for b in e.bindings}
        if shared and len(impls) < 2:
            continue
        cells = {}
        for b in e.bindings:
            rank = list(FIDELITY).index(b.fidelity)
            if b.impl not in cells or rank > list(FIDELITY).index(cells[b.impl].fidelity):
                cells[b.impl] = b
        rows.append((e, cells))
    return render(request, "alignment.html", active="alignment", rows=rows, f={"oc": oc, "shared": shared})


@app.get("/conformance", response_class=HTMLResponse, include_in_schema=False)
def conformance(request: Request, status: str = "", impl: str = ""):
    items = [b for b in report().bindings if (not status or b.status == status) and (not impl or b.impl == impl)]
    return render(request, "conformance.html", active="conformance", items=items, f={"status": status, "impl": impl})


@app.post("/recheck", include_in_schema=False)
def recheck():
    STATE["report"] = checks.run()
    return RedirectResponse("/conformance?msg=Conformance+checks+re-run", status_code=303)


@app.get("/issues", response_class=HTMLResponse, include_in_schema=False)
def issues(request: Request, kind: str = ""):
    items = [i for i in report().issues if not kind or i["kind"] == kind]
    kinds = sorted({i["kind"] for i in report().issues})
    return render(request, "issues.html", active="issues", items=items, kinds=kinds, kind=kind)


@app.get("/exports", response_class=HTMLResponse, include_in_schema=False)
def exports(request: Request):
    return render(request, "exports.html", active="exports")


# --------------------------------------------------------------------------- exports and API

def _element_dict(e) -> dict:
    d = asdict(e)
    d["concept"] = DECS[e.dec].name
    d["object_class"] = OCS[DECS[e.dec].object_class].name
    d["value_domain"] = VDS[e.vd].name
    return d


def _report_dict() -> dict:
    r = report()
    return {
        "run_at": r.run_at.isoformat(), "source": r.source, "counts": r.counts, "schema": r.schema,
        "bindings": [{**asdict(b), "status": b.status, "completeness": b.completeness} for b in r.bindings],
        "requirements": [{**asdict(q), "pct": q.pct, "met": q.met} for q in r.requirements],
        "issues": r.issues,
    }


@app.get("/export/catalogue.json", tags=["Export"])
def export_json():
    body = {
        "registry": C.REGISTRY_NAME, "registration_authority": C.REGISTRATION_AUTHORITY,
        "implementations": [asdict(i) for i in C.IMPLEMENTATIONS],
        "object_classes": [asdict(o) for o in C.OBJECT_CLASSES],
        "data_element_concepts": [asdict(d) for d in C.DATA_ELEMENT_CONCEPTS],
        "value_domains": [asdict(v) for v in C.VALUE_DOMAINS],
        "data_elements": [_element_dict(e) for e in C.DATA_ELEMENTS],
        "value_maps": [asdict(m) for m in C.VALUE_MAPS],
        "decision_contexts": [asdict(d) for d in C.DECISION_CONTEXTS],
        "conformance": _report_dict(),
    }
    return Response(json.dumps(body, indent=2, default=str), media_type="application/json",
                    headers={"Content-Disposition": "attachment; filename=neighbourhood-metadata-catalogue.json"})


def _csv(rows: list[list], header: list[str], filename: str) -> Response:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={filename}"})


@app.get("/export/data-elements.csv", tags=["Export"])
def export_elements_csv():
    rows = [[e.id, e.version, e.name, OCS[DECS[e.dec].object_class].name, DECS[e.dec].name, e.vd, VDS[e.vd].name,
             VDS[e.vd].datatype, e.layer, e.status, e.steward, e.sensitivity, e.definition, e.guide, e.reference,
             e.derivation, ";".join(e.derived_from), e.superseded_by,
             ";".join(sorted({f"{b.impl}:{b.fidelity}" for b in e.bindings}))] for e in C.DATA_ELEMENTS]
    return _csv(rows, ["identifier", "version", "name", "object_class", "concept", "value_domain_id", "value_domain",
                       "datatype", "layer", "registration_status", "steward", "sensitivity", "definition",
                       "guide_for_use", "reference", "derivation", "derived_from", "superseded_by", "implementations"],
                "data-elements.csv")


@app.get("/export/bindings.csv", tags=["Export"])
def export_bindings_csv():
    r = report()
    rows = [[b.de, ELS[b.de].name, b.impl, b.path, b.fidelity, b.status, b.population, b.populated,
             b.completeness if b.completeness is not None else "", b.nonconforming, "|".join(b.examples),
             b.checked_against, b.note] for b in r.bindings]
    return _csv(rows, ["data_element", "name", "implementation", "path", "fidelity", "status", "population",
                       "populated", "completeness_pct", "nonconforming", "examples", "checked_against", "note"],
                "bindings.csv")


@app.get("/export/sparx-ea.csv", tags=["Export"])
def export_sparx_csv():
    """One row per registered item, shaped for a CSV plus JScript import into Sparx EA:
    object classes and value domains as classes, data elements as classes in their object class package,
    with registry attributes as tagged values."""
    rows = []
    for o in C.OBJECT_CLASSES:
        rows.append([o.id, o.name, "Class", "ObjectClass", "Object classes", o.definition, "", "", "", "", "", "", ""])
    for v in C.VALUE_DOMAINS:
        perm = "; ".join(f"{a}={b}" for a, b in v.permissible)
        rows.append([v.id, v.name, "Class", "ValueDomain", "Value domains", v.definition, v.status, v.layer,
                     v.steward, "", "", v.datatype, perm])
    for e in C.DATA_ELEMENTS:
        rows.append([e.id, e.name, "Class", "DataElement", OCS[DECS[e.dec].object_class].name, e.definition, e.status,
                     e.layer, e.steward, DECS[e.dec].name, e.vd, VDS[e.vd].datatype,
                     ";".join(sorted({f"{b.impl}:{b.path}:{b.fidelity}" for b in e.bindings}))])
    return _csv(rows, ["Alias", "Name", "Type", "Stereotype", "Package", "Notes", "TV_RegistrationStatus", "TV_Layer",
                       "TV_Steward", "TV_Concept", "TV_ValueDomain", "TV_Datatype", "TV_BindingsOrPermissibleValues"],
                "sparx-ea-import.csv")


@app.get("/api/elements", tags=["API"])
def api_elements():
    return [_element_dict(e) for e in C.DATA_ELEMENTS]


@app.get("/api/elements/{eid}", tags=["API"])
def api_element(eid: str):
    if eid not in ELS:
        raise HTTPException(404, "Unknown data element")
    e = ELS[eid]
    res = [{**asdict(b), "status": b.status} for b in report().bindings if b.de == eid]
    return {**_element_dict(e), "conformance": res}


@app.get("/api/conformance", tags=["API"])
def api_conformance():
    return JSONResponse(_report_dict())
