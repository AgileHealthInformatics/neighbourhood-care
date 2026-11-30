"""Simulated terminology service: a FHIR terminology API over an illustrative subset of
SNOMED CT, ICD-10, LOINC and a hospital's local codes, with value sets and concept maps
shared by the SPR, the neighbourhood application and the metadata catalogue.

Stands in for a national terminology server. Not a SNOMED CT release."""
from __future__ import annotations

import asyncio
import os
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from . import content as T
from . import engine as E

app = FastAPI(title="Simulated terminology service", version="0.1.0",
              description="FHIR R4 terminology operations ($lookup, $validate-code, $subsumes, $expand, $translate) "
                          "over illustrative content. Not a SNOMED CT release.")
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
templates.env.globals.update(T=T, E=E, CATALOGUE_URL=os.getenv("CATALOGUE_PUBLIC_URL", ""))

# --------------------------------------------------------------------------- demonstration fault controls
# Demonstration only: lets the guided tour and the scenario scripts make the service misbehave in
# controlled ways. Enabled by TERMINOLOGY_DEMO_CONTROLS=1 (set in the synthetic Docker environment).
DEMO_CONTROLS = os.getenv("TERMINOLOGY_DEMO_CONTROLS", "") == "1"
OPERATIONS = {"translate": "/fhir/ConceptMap/$translate", "subsumes": "/fhir/CodeSystem/$subsumes",
              "validate": "$validate-code", "expand": "/fhir/ValueSet/$expand", "lookup": "/fhir/CodeSystem/$lookup"}
FAULT_MODES = {
    "http500": "Respond with HTTP 500",
    "unavailable": "Respond with HTTP 503 (operation unavailable)",
    "timeout": "Delay the response beyond the clients' timeout",
    "malformed": "Respond 200 with content that is not a FHIR Parameters resource",
}
FAULTS: dict[str, str] = {}  # operation -> mode; "all" applies to every /fhir operation
TIMEOUT_DELAY = float(os.getenv("TERMINOLOGY_TIMEOUT_DELAY", "6"))
STARTED = datetime.now().replace(microsecond=0)


def _fault_for(path: str) -> Optional[str]:
    if not path.startswith("/fhir/") or path == "/fhir/metadata":
        return None
    for op, frag in OPERATIONS.items():
        if frag in path and op in FAULTS:
            return FAULTS[op]
    return FAULTS.get("all")


@app.middleware("http")
async def release_and_faults(request: Request, call_next):
    mode = _fault_for(request.url.path) if DEMO_CONTROLS else None
    if mode == "timeout":
        await asyncio.sleep(TIMEOUT_DELAY)
    if mode == "http500":
        return PlainTextResponse("Internal Server Error (simulated)", 500)
    if mode == "unavailable":
        return JSONResponse({"resourceType": "OperationOutcome", "issue": [{"severity": "error", "code": "transient",
                             "diagnostics": "Operation temporarily unavailable (simulated)"}]}, 503)
    if mode == "malformed":
        return PlainTextResponse("<html><body>Gateway error page</body></html>", 200,
                                 headers={"content-type": "application/fhir+json"})
    response = await call_next(request)
    if request.url.path.startswith("/fhir/"):
        response.headers["X-Terminology-Release"] = T.RELEASE
    return response


def fhir(body: dict, status: int = 200) -> JSONResponse:
    return JSONResponse(body, status_code=status, media_type="application/fhir+json")


def outcome(text: str, status: int = 404, code: str = "not-found") -> JSONResponse:
    return fhir({"resourceType": "OperationOutcome", "issue": [{"severity": "error", "code": code, "diagnostics": text}]}, status)


def params(*items) -> JSONResponse:
    return fhir({"resourceType": "Parameters", "parameter": [i for i in items if i]})


def p(name: str, kind: str, value) -> Optional[dict]:
    return None if value is None else {"name": name, f"value{kind}": value}


@app.get("/healthz", include_in_schema=False)
def healthz():
    """Infrastructure health only. It deliberately says nothing about content or operations: see /status."""
    return {"status": "ok", "snomed_concepts": len(T.SNOMED_CONCEPTS)}


@app.get("/status", tags=["Status"])
def status():
    """Content and operation availability, as distinct from infrastructure health."""
    return {"release": T.RELEASE, "label": T.RELEASES[T.RELEASE]["label"], "versions": dict(T.VERSIONS),
            "artefacts": {kind: {r["id"]: r.get("version", "") for r in pool.values()}
                          for kind, pool in (("CodeSystem", E.CODE_SYSTEMS), ("ValueSet", E.VALUE_SETS),
                                             ("ConceptMap", E.CONCEPT_MAPS))},
            "operations": {op: FAULTS.get(op, FAULTS.get("all", "normal")) for op in OPERATIONS},
            "demo_controls": DEMO_CONTROLS, "started": STARTED.isoformat()}


def _demo_guard():
    if not DEMO_CONTROLS:
        return JSONResponse({"detail": "Demonstration controls are disabled outside the synthetic environment."}, 403)
    return None


@app.get("/demo", response_class=HTMLResponse, include_in_schema=False)
def demo_page(request: Request, msg: str = ""):
    return templates.TemplateResponse(request, "demo.html", {"status": status(), "modes": FAULT_MODES,
                                                             "operations": OPERATIONS, "msg": msg})


@app.post("/demo/faults", tags=["Demonstration"])
async def demo_faults(request: Request):
    """Set a fault: form or JSON with operation (translate, subsumes, validate, expand, lookup, all) and mode
    (normal or one of FAULT_MODES)."""
    if (g := _demo_guard()) is not None:
        return g
    data = dict(await request.form()) if "form" in request.headers.get("content-type", "") else await request.json()
    op, mode = data.get("operation", "all"), data.get("mode", "normal")
    if op not in list(OPERATIONS) + ["all"] or mode not in list(FAULT_MODES) + ["normal"]:
        return JSONResponse({"detail": "Unknown operation or mode"}, 400)
    if mode == "normal":
        FAULTS.pop(op, None)
    else:
        FAULTS[op] = mode
    if "form" in request.headers.get("content-type", ""):
        return RedirectResponse(f"/demo?msg={op}: {mode}", 303)
    return status()


@app.post("/demo/reset", tags=["Demonstration"])
def demo_reset(request: Request):
    if (g := _demo_guard()) is not None:
        return g
    FAULTS.clear()
    E.reload(os.getenv("TERMINOLOGY_RELEASE", "2026.1"))
    return RedirectResponse("/demo?msg=Reset to normal operation and the configured release", 303) \
        if "text/html" in request.headers.get("accept", "") else status()


@app.post("/demo/release", tags=["Demonstration"])
async def demo_release(request: Request):
    """Switch the served content release (2026.1 or 2026.2) while the service stays available."""
    if (g := _demo_guard()) is not None:
        return g
    data = dict(await request.form()) if "form" in request.headers.get("content-type", "") else await request.json()
    try:
        E.reload(data.get("release", ""))
    except KeyError as exc:
        return JSONResponse({"detail": str(exc)}, 400)
    if "form" in request.headers.get("content-type", ""):
        return RedirectResponse(f"/demo?msg=Now serving {T.RELEASES[T.RELEASE]['label']}", 303)
    return status()


@app.get("/fhir/metadata", tags=["FHIR"])
def metadata():
    return fhir({"resourceType": "CapabilityStatement", "status": "active", "kind": "instance", "fhirVersion": "4.0.1",
                 "software": {"name": "Simulated terminology service", "version": "0.1.0"}, "format": ["json"],
                 "rest": [{"mode": "server", "resource": [
                     {"type": "CodeSystem", "operation": [{"name": "lookup"}, {"name": "validate-code"}, {"name": "subsumes"}]},
                     {"type": "ValueSet", "operation": [{"name": "expand"}, {"name": "validate-code"}]},
                     {"type": "ConceptMap", "operation": [{"name": "translate"}]}]}]})


@app.get("/fhir/{kind}", tags=["FHIR"])
def search(kind: str):
    pool = {"CodeSystem": E.CODE_SYSTEMS, "ValueSet": E.VALUE_SETS, "ConceptMap": E.CONCEPT_MAPS}.get(kind)
    if pool is None:
        return outcome(f"Unsupported resource type {kind}", 400, "not-supported")
    items = [{k: v for k, v in r.items() if k != "concept"} for r in pool.values()]
    return fhir({"resourceType": "Bundle", "type": "searchset", "total": len(items), "entry": [{"resource": r} for r in items]})


@app.get("/fhir/CodeSystem/$lookup", tags=["FHIR"])
def cs_lookup(system: str, code: str):
    r = E.lookup(system, code)
    if not r:
        return outcome(f"Code {code} not found in {system}")
    props = [{"name": "property", "part": [{"name": "code", "valueCode": rel}, {"name": "value", "valueCode": c}]}
             for rel in ("parent", "child") for c in r.get(rel, [])]
    return fhir({"resourceType": "Parameters", "parameter": [p("name", "String", r["name"]), p("display", "String", r["display"]),
                                                             p("code", "Code", code), p("system", "Uri", system)] + props})


@app.get("/fhir/CodeSystem/$validate-code", tags=["FHIR"])
def cs_validate(system: str, code: str, display: Optional[str] = None):
    r = E.validate_code(system, code, None, display)
    return params(p("result", "Boolean", r["result"]), p("display", "String", r.get("display")), p("message", "String", r.get("message")))


@app.get("/fhir/ValueSet/$validate-code", tags=["FHIR"])
def vs_validate(url: str, system: str, code: str, display: Optional[str] = None):
    if url not in E.VALUE_SETS:
        return outcome(f"Unknown value set {url}")
    r = E.validate_code(system, code, url, display)
    return params(p("result", "Boolean", r["result"]), p("display", "String", r.get("display")), p("message", "String", r.get("message")))


@app.get("/fhir/CodeSystem/$subsumes", tags=["FHIR"])
def cs_subsumes(system: str, codeA: str, codeB: str):
    try:
        return params(p("outcome", "Code", E.subsumes(system, codeA, codeB)))
    except KeyError as exc:
        return outcome(str(exc), 400, "invalid")


@app.get("/fhir/ValueSet/$expand", tags=["FHIR"])
def vs_expand(url: str, filter: str = ""):
    try:
        return fhir(E.expand(url, filter))
    except KeyError as exc:
        return outcome(str(exc))


@app.get("/fhir/ConceptMap/$translate", tags=["FHIR"])
def cm_translate(system: str, code: str, targetsystem: str = "", url: str = ""):
    r = E.translate(system, code, targetsystem, url)
    matches = [{"name": "match", "part": [i for i in [
        p("equivalence", "Code", m["equivalence"]), p("concept", "Coding", m["concept"]), p("source", "Uri", m["source"]),
        p("comment", "String", m.get("comment") or None)] if i]}
        for m in r["match"]]
    extra = [p("message", "String", r["message"])] if r["message"] else []
    if r.get("conceptMapVersion"):
        extra.append(p("conceptMapVersion", "String", r["conceptMapVersion"]))
    return fhir({"resourceType": "Parameters", "parameter": [p("result", "Boolean", r["result"])] + extra + matches})


@app.get("/fhir/{kind}/{rid}", tags=["FHIR"])
def read(kind: str, rid: str):
    if kind not in ("CodeSystem", "ValueSet", "ConceptMap"):
        return outcome(f"Unsupported resource type {kind}", 400, "not-supported")
    r = E.by_id(kind, rid)
    return fhir(r) if r else outcome(f"{kind}/{rid} not found")


# --------------------------------------------------------------------------- browser

@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def home(request: Request, system: str = T.SNOMED, code: str = ""):
    result = E.lookup(system, code) if code else None
    return templates.TemplateResponse(request, "home.html", {"system": system, "code": code, "result": result,
                                                             "ancestors": sorted(E.ancestors(code)) if result and system == T.SNOMED else []})


@app.get("/valueset/{rid}", response_class=HTMLResponse, include_in_schema=False)
def valueset_page(rid: str, request: Request):
    vs = E.by_id("ValueSet", rid)
    if not vs:
        return HTMLResponse("Not found", 404)
    return templates.TemplateResponse(request, "valueset.html", {"vs": vs, "exp": E.expand(vs["url"])})


@app.get("/conceptmap/{rid}", response_class=HTMLResponse, include_in_schema=False)
def conceptmap_page(rid: str, request: Request):
    cm = E.by_id("ConceptMap", rid)
    if not cm:
        return HTMLResponse("Not found", 404)
    return templates.TemplateResponse(request, "conceptmap.html", {"cm": cm})


@app.get("/hierarchy", response_class=HTMLResponse, include_in_schema=False)
def hierarchy(request: Request):
    children: dict[str, list[str]] = {}
    for c, (_, parents) in T.SNOMED_CONCEPTS.items():
        for par in parents or ["ROOT"]:
            children.setdefault(par, []).append(c)
    for k in children:
        children[k].sort(key=lambda c: T.SNOMED_CONCEPTS[c][0])
    return templates.TemplateResponse(request, "hierarchy.html", {"children": children})
