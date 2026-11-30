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

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from . import assurance, checks
from . import assurance_content as AC
from . import content as C
from . import decision_engine as D
from .model import ASSURANCE_ROLES, CRITICALITIES, EQUIVALENCE, EVIDENCE_TYPES, FIDELITY, LAYERS, REVIEW, STATUSES, VERIFICATION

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
templates.env.globals.update(ELS=ELS, VDS=VDS, DECS=DECS, OCS=OCS, IMPLS=IMPLS, VMS=VMS, DCS=DCS, C=C, D=D, AC=AC,
                             FIDELITY=FIDELITY, LAYERS=LAYERS, STATUSES=STATUSES, EQUIVALENCE=EQUIVALENCE,
                             VERIFICATION=VERIFICATION, REVIEW=REVIEW, EVIDENCE_TYPES=EVIDENCE_TYPES,
                             ASSURANCE_ROLES=ASSURANCE_ROLES, CRITICALITIES=CRITICALITIES,
                             BINDINGS=assurance.BINDINGS)
templates.env.filters["css"] = D.css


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


def decision(cid: str) -> dict:
    return next(d for d in report().decisions if d["id"] == cid)


def impact(service: str) -> list[dict]:
    """Decisions and requirements that depend on a service, strongest dependency first."""
    out = []
    for dc in C.DECISION_CONTEXTS:
        hits = []
        for q in dc.requirements:
            for dep in q.services:
                d = C.DEP.get(dep)
                if d and d.service == service:
                    hits.append((q, d))
        if hits:
            strength = min((d.strength for _, d in hits), key=CRITICALITIES.index)
            out.append({"dc": dc, "requirements": hits, "strength": strength})
    return sorted(out, key=lambda x: CRITICALITIES.index(x["strength"]))


def matrix() -> dict:
    services = list(C.SERVICE_NAMES)
    rows = {}
    for dc in C.DECISION_CONTEXTS:
        cells = {}
        for q in dc.requirements:
            for dep in q.services:
                d = C.DEP.get(dep)
                if d:
                    # a dependency is only as strong as the weaker of the requirement and the dependency
                    s_ = max(q.criticality, d.strength, key=CRITICALITIES.index)
                    if d.service not in cells or CRITICALITIES.index(s_) < CRITICALITIES.index(cells[d.service]):
                        cells[d.service] = s_
        rows[dc.id] = cells
    return {"services": services, "rows": rows}


def assurance_summary() -> dict:
    reviews = assurance.all_reviews()
    versions = assurance._versions_now()
    rows = [assurance.binding_assurance(bid, reviews, versions) for bid in assurance.BINDINGS]
    tally = lambda key: {k: sum(1 for r in rows if r[key] == k) for k in dict.fromkeys(r[key] for r in rows)}
    return {"rows": rows, "declared": tally("declared"), "verification": tally("verification"), "review": tally("review"),
            "unverified_exact": [r for r in rows if r["unverified_exact"]], "invalidated": [r for r in rows if r["invalidated"]],
            "reviews": reviews, "versions": versions}


templates.env.globals.update(decision=decision, impact=impact)


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def home(request: Request):
    r = report()
    down = [k for k, v in r.services.items() if v.get("state") in ("UNAVAILABLE", "DEGRADED")]
    affected = {k: impact(k) for k in down}
    a = assurance_summary()
    return render(request, "home.html", active="home", down=down, affected=affected, a=a, history=assurance.runs(6))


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
    policy = _policy() if cid == "NHC-DC-05" else None
    recs = _reconciliations() if cid == "NHC-DC-05" else []
    return render(request, "context.html", active="contexts", dc=DCS[cid], d=decision(cid), policy=policy, recs=recs)


def _policy() -> dict:
    return json.loads((Path(__file__).parent / "policies" / "NHC-DC-05-instance.json").read_text())


def _reconciliations() -> list[dict]:
    """Instance-level decisions recorded by the neighbourhood application (read from its database)."""
    try:
        from sqlalchemy import select
        from app import models as m
        session, _, engine = checks._ncc_session()
        try:
            return [{"patient_id": x.patient_id, "source": f"{x.source_display} ({x.source_code})", "status": x.status,
                     "decision": x.decision_status, "release": x.terminology_release, "policy": x.policy_version,
                     "reasons": x.reasons, "assessed_at": x.assessed_at}
                    for x in session.scalars(select(m.ConditionReconciliation).order_by(m.ConditionReconciliation.id.desc()))]
        finally:
            session.close()
            engine.dispose()
    except Exception:
        return []


# --------------------------------------------------------------------------- semantic assurance

@app.get("/assurance", response_class=HTMLResponse, include_in_schema=False)
def assurance_page(request: Request, impl: str = "", declared: str = "", verification: str = "", review: str = "",
                   priority: str = "", unverified_exact: str = ""):
    a = assurance_summary()
    rows = [r for r in a["rows"] if (not impl or r["binding"].impl == impl) and (not declared or r["declared"] == declared)
            and (not verification or r["verification"] == verification) and (not review or r["review"] == review)
            and (not priority or r["binding"].id in AC.PRIORITY_BINDINGS)
            and (not unverified_exact or r["unverified_exact"])]
    return render(request, "assurance.html", active="assurance", a=a, rows=rows,
                  f={"impl": impl, "declared": declared, "verification": verification, "review": review,
                     "priority": priority, "unverified_exact": unverified_exact})


@app.get("/bindings/{bid}", response_class=HTMLResponse, include_in_schema=False)
def binding_page(bid: str, request: Request):
    if bid not in assurance.BINDINGS:
        raise HTTPException(404, "Unknown binding")
    ba = assurance.binding_assurance(bid)
    check = next((x for x in report().bindings if x.bid == bid), None)
    deps = [(dc, q) for dc in C.DECISION_CONTEXTS for q in dc.requirements if bid in q.bindings]
    issues = [i for i in report().issues if ba["element"].id in i["elements"]]
    return render(request, "binding.html", active="assurance", ba=ba, check=check, deps=deps, issues=issues,
                  reviews=[x for x in assurance.all_reviews() if x["assessment"] in {r["a"].id for r in ba["assessments"]}])


@app.get("/reviews", response_class=HTMLResponse, include_in_schema=False)
def reviews_page(request: Request):
    reviews = assurance.all_reviews()
    queue = []
    for a in AC.ASSESSMENTS:
        st = assurance.review_status(a.id, reviews)
        mine = [r for r in reviews if r["assessment"] == a.id]
        contested = a.outcome in ("contradicted", "inconclusive") or any(r["decision"] in ("challenge", "reject") for r in mine)
        if st in ("unreviewed", "self-reviewed") or contested:
            queue.append({"a": a, "status": st, "contested": contested, "reviews": mine})
    return render(request, "reviews.html", active="reviews", queue=queue, reviews=reviews)


@app.post("/reviews", include_in_schema=False)
def review_post(assessment: str = Form(...), reviewer: str = Form(...), decision: str = Form(...), comment: str = Form("")):
    ok, msg = assurance.add_review(assessment, reviewer, decision, comment)
    return RedirectResponse(f"/reviews?msg={msg}", status_code=303)


# --------------------------------------------------------------------------- dependencies and resilience

@app.get("/dependencies", response_class=HTMLResponse, include_in_schema=False)
def dependencies_page(request: Request, service: str = ""):
    return render(request, "dependencies.html", active="dependencies", mx=matrix(), service=service,
                  hits=impact(service) if service else [], change=change_impact())


def change_impact() -> dict:
    """Terminology version change impact: assessments, bindings, adopted diagnoses and requirements affected."""
    versions = assurance._versions_now()
    invalid = [(a, assurance.validity(a.id, versions)) for a in AC.ASSESSMENTS if a.validity_conditions]
    invalid = [(a, v) for a, v in invalid if v["state"] != "valid"]
    recs = [r for r in _reconciliations() if r["status"] == "Reassessment required"]
    from terminology import client as terminology
    cache = terminology.cache_stats()
    reqs = [(dc, q) for dc in C.DECISION_CONTEXTS for q in dc.requirements
            if any(C.DEP[d].service == "TERM" for d in q.services if d in C.DEP)]
    return {"versions": versions, "invalid": invalid, "recs": recs, "cache": cache, "requirements": reqs,
            "release": report().services.get("TERM", {}).get("release")}


@app.get("/resilience", response_class=HTMLResponse, include_in_schema=False)
def resilience_page(request: Request):
    from terminology import client as terminology
    r = report()
    down = [k for k, v in r.services.items() if v.get("state") in ("UNAVAILABLE", "DEGRADED")]
    return render(request, "resilience.html", active="resilience", probe=terminology.probe(),
                  cache=terminology.cache_stats(), down=down, affected={k: impact(k) for k in down},
                  history=assurance.runs(20))


@app.get("/history", response_class=HTMLResponse, include_in_schema=False)
def history_page(request: Request, a: int = 0, b: int = 0):
    runs = assurance.runs(100)
    ra, rb = (assurance.get_run(a) if a else None), (assurance.get_run(b) if b else None)
    if not ra and len(runs) > 1:
        ra, rb = runs[1], runs[0]
    return render(request, "history.html", active="history", runs=runs, ra=ra, rb=rb)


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
async def recheck(request: Request):
    form = await request.form()
    STATE["report"] = checks.run(label=str(form.get("label", "")))
    nxt = str(form.get("next", "/conformance"))
    return RedirectResponse(f"{nxt}?msg=Assessment+re-run+and+recorded+in+the+history", status_code=303)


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
        "requirements": [{**asdict(q), "pct": q.pct, "value": q.value} for q in r.requirements],
        "decisions": r.decisions, "services": r.services, "errors": r.errors, "issues": r.issues,
        "note": D.SAFETY_NOTE,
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


# --------------------------------------------------------------------------- assurance APIs

def _binding_json(bid: str) -> dict:
    ba = assurance.binding_assurance(bid)
    b, e = ba["binding"], ba["element"]
    return {"id": b.id, "version": b.version, "data_element": e.id, "data_element_name": e.name, "implementation": b.impl,
            "path": b.path, "declared_fidelity": b.fidelity, "verification": ba["verification"], "review": ba["review"],
            "unverified_exact_claim": ba["unverified_exact"], "note": b.note, "rationale": b.rationale}


@app.get("/api/bindings/{bid}", tags=["Assurance API"])
def api_binding(bid: str):
    if bid not in assurance.BINDINGS:
        raise HTTPException(404, "Unknown binding")
    return _binding_json(bid)


@app.get("/api/bindings/{bid}/assessments", tags=["Assurance API"])
def api_binding_assessments(bid: str):
    if bid not in assurance.BINDINGS:
        raise HTTPException(404, "Unknown binding")
    ba = assurance.binding_assurance(bid)
    return {"binding": _binding_json(bid), "assessments": [
        {**asdict(r["a"]), "review_status": r["review"], "validity": r["validity"], "semantic_method": r["semantic"],
         "evidence_records": [asdict(AC.EV[x]) for x in r["a"].evidence if x in AC.EV]} for r in ba["assessments"]]}


@app.post("/api/bindings/{bid}/reviews", tags=["Assurance API"])
async def api_binding_review(bid: str, request: Request):
    """Register a review in the demonstration workflow: {"assessment", "reviewer", "decision", "comment"}."""
    body = await request.json()
    a = AC.AS.get(body.get("assessment", ""))
    if not a or a.binding != bid:
        raise HTTPException(400, "The assessment does not belong to this binding")
    ok, msg = assurance.add_review(a.id, body.get("reviewer", ""), body.get("decision", ""), body.get("comment", ""))
    return JSONResponse({"ok": ok, "message": msg}, status_code=200 if ok else 400)


@app.get("/api/decisions/{cid}/assessment", tags=["Assurance API"])
def api_decision(cid: str):
    if cid not in DCS:
        raise HTTPException(404, "Unknown decision context")
    r = report()
    return {"decision": decision(cid), "run_at": r.run_at.isoformat(), "note": D.SAFETY_NOTE,
            "requirements": [{**asdict(q), "value": q.value} for q in r.requirements if q.context == cid]}


@app.get("/api/decisions/{cid}/dependencies", tags=["Assurance API"])
def api_decision_dependencies(cid: str):
    if cid not in DCS:
        raise HTTPException(404, "Unknown decision context")
    dc = DCS[cid]
    return {"decision_context": cid, "requirements": [
        {"id": q.id, "criticality": q.criticality, "bindings": q.bindings, "data_elements": q.elements,
         "services": [asdict(C.DEP[d]) for d in q.services if d in C.DEP]} for q in dc.requirements]}


@app.get("/api/decisions/NHC-DC-05/policy", tags=["Assurance API"])
def api_policy():
    """The versioned instance policy distributed to the neighbourhood application."""
    return _policy()


@app.get("/api/dependencies/impact", tags=["Assurance API"])
def api_impact(service: str):
    return [{"decision_context": h["dc"].id, "name": h["dc"].name, "strength": h["strength"],
             "current_status": decision(h["dc"].id)["status"],
             "requirements": [{"id": q.id, "text": q.text, "criticality": q.criticality, "dependency": d.id,
                               "operation": d.operation, "artefact": d.artefact, "failure_consequence": d.failure_consequence}
                              for q, d in h["requirements"]]} for h in impact(service)]


@app.get("/api/assessments/history", tags=["Assurance API"])
def api_history(limit: int = 50):
    return jsonable(assurance.runs(limit))


def jsonable(x):
    return json.loads(json.dumps(x, default=str))


@app.get("/api/resilience/status", tags=["Assurance API"])
def api_resilience():
    from terminology import client as terminology
    r = report()
    return jsonable({"assessed_at": r.run_at, "services": r.services, "terminology_probe": terminology.probe(),
                     "decisions": r.decisions, "cache": terminology.cache_stats()})


@app.post("/api/assessments/run", tags=["Assurance API"])
async def api_run(request: Request):
    try:
        body = await request.json()
    except Exception:
        body = {}
    STATE["report"] = checks.run(label=body.get("label", ""))
    r = STATE["report"]
    return jsonable({"history_id": r.history_id, "label": r.label, "run_at": r.run_at, "services": r.services,
                     "decisions": r.decisions, "errors": r.errors})


@app.get("/api/terminology/change-impact", tags=["Assurance API"])
def api_change_impact():
    ci = change_impact()
    return jsonable({"release": ci["release"], "versions": ci["versions"],
                     "invalidated_assessments": [{"assessment": a.id, "binding": a.binding, **v} for a, v in ci["invalid"]],
                     "adopted_diagnoses_requiring_reassessment": ci["recs"], "cache": ci["cache"],
                     "dependent_requirements": [f"{dc.id} {q.id}" for dc, q in ci["requirements"]]})


@app.post("/demo/terminology-cache", tags=["Demonstration"])
async def demo_cache(request: Request):
    """Demonstration only: control the catalogue's cached terminology evidence."""
    from terminology import client as terminology
    data = await request.json()
    action = data.get("action", "clear")
    if action == "clear":
        terminology.clear_cache()
    elif action == "max-age":
        terminology.set_max_age(data.get("operation", "all"), int(data.get("seconds", 0)))
    elif action == "reset":
        terminology.reset_policy()
    return terminology.cache_stats()
