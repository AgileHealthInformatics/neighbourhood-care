"""Semantic resilience scenarios against the running stack (SR-01 to SR-14).

Uses only the Python standard library. Run after `docker compose up -d --build`:

    python scripts/resilience_scenarios.py            # demonstration fault controls for every scenario
    python scripts/resilience_scenarios.py --docker   # also stops and starts the terminology and events containers

Without Docker, set SCENARIO_STOP_TERMINOLOGY / SCENARIO_START_TERMINOLOGY (and _EVENTS) to shell commands that
stop and start those services, to exercise a real interruption rather than a simulated one.

Each scenario records a labelled assessment in the catalogue's history, so the baseline, degraded and recovered
runs can be compared afterwards at http://localhost:8200/history. Results are also written to
scenario-results.json. The fault controls are demonstration functionality and are disabled outside the synthetic
environment (TERMINOLOGY_DEMO_CONTROLS=0).
"""
from __future__ import annotations

import http.cookiejar
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HOST = os.getenv("SMOKE_HOST", "http://localhost")
PORTS = {"app": int(os.getenv("APP_PORT", 8000)), "spr": int(os.getenv("SPR_PORT", 8100)),
         "catalogue": int(os.getenv("CATALOGUE_PORT", 8200)), "terminology": int(os.getenv("TERMINOLOGY_PORT", 8300)),
         "events": int(os.getenv("EVENTS_PORT", 8400))}
DOCKER = "--docker" in sys.argv
RESULTS: list[dict] = []
jar = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
SPR_HEADERS = {"X-SPR-Role-Tier": "clinical", "X-SPR-Legitimate-Relationship": "Care team member (scenario script)",
               "X-SPR-User": "Scenario script", "X-SPR-Org": "Riverside INT"}


def url(svc, path):
    return f"{HOST}:{PORTS[svc]}{path}"


def call(method, svc, path, body=None, form=None, headers=None, timeout=60):
    data, h = None, dict(headers or {})
    if body is not None:
        data, h["Content-Type"] = json.dumps(body).encode(), "application/json"
    if form is not None:
        data, h["Content-Type"] = urllib.parse.urlencode(form).encode(), "application/x-www-form-urlencoded"
    req = urllib.request.Request(url(svc, path), data=data, method=method, headers=h)
    try:
        with opener.open(req, timeout=timeout) as r:
            raw = r.read().decode()
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def fault(op, mode):
    out = call("POST", "terminology", "/demo/faults", {"operation": op, "mode": mode})
    if mode == "normal":
        # Probing closes the clients' short circuit breakers, so they try the live service again at once.
        call("GET", "spr", "/demo/terminology-cache")
        call("GET", "app", "/api/resilience")
    return out


def run(label):
    return call("POST", "catalogue", "/api/assessments/run", {"label": label}, timeout=180)


def status(rep, cid):
    return next(d["status"] for d in rep["decisions"] if d["id"] == cid)


def outcome(cid, rid):
    dec = call("GET", "catalogue", f"/api/decisions/{cid}/assessment")
    return next(q["outcome"] for q in dec["requirements"] if q["requirement"] == rid)


def record(sid, title, expected, ok, detail=""):
    RESULTS.append({"id": sid, "scenario": title, "expected": expected, "passed": bool(ok), "detail": detail})
    print(f"{'PASS' if ok else 'FAIL'} {sid} {title}\n      expected: {expected}\n      observed: {detail}")


def compose(*args):
    subprocess.run(["docker", "compose", *args], check=True)


def can_stop(name):
    return DOCKER or bool(os.getenv(f"SCENARIO_STOP_{name.upper()}"))


def stop(name):
    """Stop a service for real: docker compose, or a command in SCENARIO_STOP_<NAME> (for a non-Docker run)."""
    compose("stop", name) if DOCKER else subprocess.run(os.environ[f"SCENARIO_STOP_{name.upper()}"], shell=True)


def start(name):
    compose("start", name) if DOCKER else subprocess.run(os.environ[f"SCENARIO_START_{name.upper()}"], shell=True)


def wait_terminology(up=True, seconds=60):
    for _ in range(seconds):
        try:
            with urllib.request.urlopen(url("terminology", "/healthz"), timeout=2):
                if up:
                    return True
        except Exception:
            if not up:
                return True
        time.sleep(1)
    return False


def spr_conditions(nhs):
    b = call("GET", "spr", f"/fhir/Patient/$summary?identifier={nhs}", headers=SPR_HEADERS)
    return [e["resource"] for e in b.get("entry", []) if e["resource"]["resourceType"] == "Condition"]


def tags(c):
    return {t["code"] for t in c.get("meta", {}).get("tag", [])}


def main():
    for svc in ("terminology", "events"):
        call("POST", svc, "/demo/reset") if svc == "terminology" else None
    call("POST", "app", "/login", form={"practitioner_id": "1"})
    patients = [p for p in call("GET", "app", "/api/patients") if not p.get("restricted")]
    # A person whose SPR record holds a local hospital code and a hospital diagnosis to reconcile
    target = None
    for p in patients:  # prefer someone whose SPR record holds the local frailty code, which release 2026.2 remaps
        conds = spr_conditions(p["nhs_number"])
        local = sorted((c for c in conds if c["code"]["coding"][0]["system"].endswith("local-diagnosis")),
                       key=lambda c: c["code"]["coding"][0]["code"] != "RGH-DX-0457")
        if local and (target is None or local[0]["code"]["coding"][0]["code"] == "RGH-DX-0457"):
            target = (p, conds, local)
            if local[0]["code"]["coding"][0]["code"] == "RGH-DX-0457":
                break
    p, conds, local = target
    pid, nhs = p["id"], p["nhs_number"]
    print(f"Scenario patient: {p['name']} (record {pid})\n")

    # SR-01 baseline -----------------------------------------------------------------------------------
    base = run("SR-01 baseline: all services available")
    record("SR-01", "All services available", "Reproducible baseline; DC-05 unsupported on its duplicate requirement",
           status(base, "NHC-DC-05") == "Unsupported" and base["services"]["TERM"]["state"] == "AVAILABLE",
           f"DC-05 {status(base, 'NHC-DC-05')}, DC-01 {status(base, 'NHC-DC-01')}")
    call("GET", "app", f"/patients/{pid}")  # warms the application's cache for this person

    # SR-05 translation returns HTTP 500 ----------------------------------------------------------------
    call("POST", "spr", "/demo/terminology-cache", {"action": "clear"})
    fault("translate", "http500")
    c = next(c for c in spr_conditions(nhs) if c["id"] == local[0]["id"])
    t = tags(c)
    record("SR-05", "Translation operation returns HTTP 500", "No false assertion that a mapping does not exist",
           "translation-not-assessed" in t and "unmapped-local-code" not in t, ", ".join(sorted(t)))
    fault("translate", "normal")

    # SR-06 subsumption times out -------------------------------------------------------------------------
    call("POST", "spr", "/demo/terminology-cache", {"action": "clear"})
    fault("subsumes", "timeout")
    hosp = [c for c in spr_conditions(nhs) if not c["meta"]["source"].endswith("gp-connect")]
    unknown = [c for c in hosp if "duplicate-status-unknown" in tags(c)]
    record("SR-06", "Subsumption operation times out", "Duplicate status unknown rather than falsely negative",
           unknown and not any("not-in-gp-record" in tags(c) for c in unknown),
           f"{len(unknown)} of {len(hosp)} hospital diagnoses: duplicate status unknown")
    fault("subsumes", "normal")

    # SR-07 value-set validation unavailable ----------------------------------------------------------------
    call("POST", "app", "/demo/terminology-cache", {"action": "clear"})
    fault("validate", "unavailable")
    cand = next((c for c in hosp if c["code"]["coding"][0]["system"].endswith("sct")), hosp[0])
    r = call("POST", "app", f"/patients/{pid}/spr/adopt-condition", form={"resource_id": cand["id"], "confirm_mapping": "1"})
    record("SR-07", "Value-set validation unavailable", "No automatic fallback classification; not adopted",
           "Not adopted" in r, "Adoption deferred" if "Not adopted" in r else "Adopted")
    fault("validate", "normal")

    # SR-11 malformed content ---------------------------------------------------------------------------
    call("POST", "spr", "/demo/terminology-cache", {"action": "clear"})
    fault("all", "malformed")
    t = tags(next(c for c in spr_conditions(nhs) if c["id"] == local[0]["id"]))
    record("SR-11", "Terminology returns malformed content", "Response rejected and evidence marked unavailable",
           "translation-not-assessed" in t, ", ".join(sorted(t)))
    fault("all", "normal")

    # SR-03 stopped with compatible caches --------------------------------------------------------------
    spr_conditions(nhs)  # warm the SPR cache
    real = can_stop("terminology")
    stop_label = "terminology stopped" if real else "terminology unavailable (fault control)"
    if real:
        stop("terminology")
        wait_terminology(up=False)
    else:
        fault("all", "unavailable")
    t = tags(next(c for c in spr_conditions(nhs) if c["id"] == local[0]["id"]))
    record("SR-03", f"{stop_label.capitalize()}, compatible caches", "Explicitly limited cached operation",
           "cached-translation" in t, ", ".join(sorted(t)))

    # SR-02 and SR-14 empty caches --------------------------------------------------------------------------
    call("POST", "spr", "/demo/terminology-cache", {"action": "clear"})
    conds_down = spr_conditions(nhs)
    t = tags(next(c for c in conds_down if c["id"] == local[0]["id"]))
    record("SR-02", f"{stop_label.capitalize()}, empty caches", "Original SPR data available; dependent assessments unknown",
           len(conds_down) == len(conds) and "translation-not-assessed" in t,
           f"{len(conds_down)} of {len(conds)} conditions returned with original coding; {', '.join(sorted(t))}")
    page = call("GET", "app", f"/patients/{pid}")
    record("SR-14", "SPR responds with unassessed conditions", "Original information shown with explicit limitations",
           "translation-not-assessed" in page or "could not be performed" in page or "Not assured" in page,
           "Record shows the SPR panel with semantic limitations")

    # SR-08 new diagnosis during the outage -------------------------------------------------------------
    call("POST", "app", "/demo/terminology-cache", {"action": "clear"})
    r = call("POST", "app", f"/patients/{pid}/spr/adopt-condition", form={"resource_id": local[0]["id"]})
    record("SR-08", "New hospital diagnosis arrives during the outage", "Pending reconciliation; risk update prevented",
           "Not adopted" in r and "unchanged" in r, "Recorded as pending reconciliation" if "pending" in r else r[:120])

    # SR-12 and SR-04 catalogue during the outage --------------------------------------------------------
    down = run(f"SR-12 {stop_label}")
    record("SR-12", "Catalogue loses terminology access", "Unrelated catalogue checks continue",
           outcome("NHC-DC-01", "R1") == "PASS" and down["services"]["TERM"]["state"] == "UNAVAILABLE"
           and outcome("NHC-DC-01", "R3") in ("PASS", "UNAVAILABLE"),
           f"DC-01 R1 {outcome('NHC-DC-01', 'R1')} (database); R3 {outcome('NHC-DC-01', 'R3')} (terminology membership, "
           f"from cached evidence within its permitted age if PASS); DC-01 {status(down, 'NHC-DC-01')}")
    call("POST", "catalogue", "/demo/terminology-cache", {"action": "max-age", "operation": "all", "seconds": 0})
    time.sleep(1.2)
    stale = run("SR-04 cached evidence expired during the outage")
    record("SR-04", "Cached evidence expires during the outage", "Affected decisions become not assured",
           status(stale, "NHC-DC-01") == "Not assured", f"DC-01 {status(stale, 'NHC-DC-01')}")
    call("POST", "catalogue", "/demo/terminology-cache", {"action": "reset"})

    # SR-09 restoration ---------------------------------------------------------------------------------
    if real:
        start("terminology")
        wait_terminology(up=True)
    else:
        fault("all", "normal")
    tick = call("POST", "app", "/resilience/run")
    res = call("GET", "app", "/api/resilience")
    rec = run("SR-09 terminology restored")
    record("SR-09", "Terminology service restored", "Pending assessments are re-evaluated",
           tick["terminology"] == "AVAILABLE" and (tick.get("last_result") or {}).get("reassessed", 0) >= 1,
           f"{tick.get('last_result')}; reconciliations now {res['reconciliations']}; DC-01 {status(rec, 'NHC-DC-01')}")

    # SR-10 concept map version change ------------------------------------------------------------------
    r = call("POST", "app", f"/patients/{pid}/spr/adopt-condition", form={"resource_id": local[0]["id"], "confirm_mapping": "1"})
    adopted = "adopted from the SPR" in r
    call("POST", "terminology", "/demo/release", {"release": "2026.2"})
    tick = call("POST", "app", "/resilience/run")
    ver = run("SR-10 terminology release 2026.2")
    impact = call("GET", "catalogue", "/api/terminology/change-impact")
    record("SR-10", "Concept map version changes", "Previous assessments flagged for version-related reassessment",
           outcome("NHC-DC-05", "R3") == "STALE" and impact["invalidated_assessments"],
           f"DC-05 R3 {outcome('NHC-DC-05', 'R3')}; {len(impact['invalidated_assessments'])} assessment(s) invalidated; "
           f"{len(impact['adopted_diagnoses_requiring_reassessment'])} adopted diagnosis(es) flagged"
           + ("" if adopted else " (frailty diagnosis not adopted beforehand)"))
    call("POST", "terminology", "/demo/release", {"release": "2026.1"})

    # SR-13 events unavailable ----------------------------------------------------------------------------
    if can_stop("events"):
        stop("events")
        time.sleep(2)
        ev = run("SR-13 event service stopped")
        record("SR-13", "Catalogue loses access to the event service", "Events reported as unavailable, not absent",
               outcome("NHC-DC-09", "R1") == "UNAVAILABLE", f"DC-09 R1 {outcome('NHC-DC-09', 'R1')}")
        start("events")
        time.sleep(3)
    else:
        print("SKIP SR-13 (needs --docker to stop the event service)")
    run("Recovered: all services available")

    with open("scenario-results.json", "w") as f:
        json.dump(RESULTS, f, indent=2)
    failed = [r for r in RESULTS if not r["passed"]]
    print(f"\n{len(RESULTS) - len(failed)} of {len(RESULTS)} scenarios behaved as expected. History: {url('catalogue', '/history')}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
