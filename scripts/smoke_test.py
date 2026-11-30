"""End-to-end smoke test for the running Docker stack.

Run after `docker compose up --build` (standard library only):

    python scripts/smoke_test.py

It checks every service is healthy, then simulates a hospital admission in the SPR
and confirms that the event travels through the event notification service to the
neighbourhood application, which turns it into action. Exits non-zero on failure.
"""
from __future__ import annotations

import http.cookiejar
import json
import os
import sys
import time
import urllib.parse
import urllib.request

HOST = os.getenv("SMOKE_HOST", "http://localhost")
PORTS = {"app": 8000, "spr": 8100, "catalogue": 8200, "terminology": 8300, "events": 8400}
jar = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def url(service: str, path: str) -> str:
    return f"{HOST}:{PORTS[service]}{path}"


def get(service: str, path: str):
    with opener.open(url(service, path), timeout=10) as r:
        body = r.read().decode()
        return json.loads(body) if r.headers.get_content_type().endswith("json") else body


def post_form(service: str, path: str, data: dict) -> None:
    opener.open(urllib.request.Request(url(service, path), data=urllib.parse.urlencode(data).encode()), timeout=10).read()


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {label}{(': ' + detail) if detail else ''}")
    if not ok:
        sys.exit(1)


for name in PORTS:
    check(f"{name} healthy", get(name, "/healthz").get("status") == "ok")

term = get("terminology", "/fhir/CodeSystem/$subsumes?system=http://snomed.info/sct&codeA=59621000&codeB=38341003")
check("terminology subsumption", term["parameter"][0]["valueCode"] == "subsumed-by")

post_form("app", "/login", {"practitioner_id": "1"})
patients = [p for p in get("app", "/api/patients") if not p["restricted"]]
check("app lists patients", bool(patients), f"{len(patients)} visible")
nhs = patients[0]["nhs_number"]

subs = get("events", "/subscriptions")
check("app subscribed to events", len(subs) >= 3, f"{len(subs)} subscriptions")

post_form("spr", "/console/hospital-event", {"nhs": nhs, "event": "admission", "reason": "Smoke test admission"})
received = None
for _ in range(20):
    received = next((e for e in get("app", "/api/events") if e["nhs_number"] == nhs and e["type"] == "hospital-admission"), None)
    if received:
        break
    time.sleep(1)
check("admission event delivered and assigned", bool(received) and received["status"] == "Assigned",
      received["action_taken"] if received else "not received within 20 seconds")
post_form("spr", "/console/hospital-event", {"nhs": nhs, "event": "discharge"})

conf = get("catalogue", "/api/conformance")
check("catalogue reads the live database", conf["source"] == "Live neighbourhood database")
check("catalogue finds no orphan bindings", not conf["schema"]["orphan_bindings"])
check("catalogue assesses every decision context", len(conf["decisions"]) == 9,
      ", ".join(f"{d['id']} {d['status']}" for d in conf["decisions"]))
check("terminology reports content and operations", get("terminology", "/status")["release"] in ("2026.1", "2026.2"))
print("All smoke tests passed.")
