"""Simulated event notification service (publish and subscribe).

Modelled on the pattern of the national Multicast Notification Service:
* publishers send events in a constrained CloudEvents 1.0 envelope;
* a filtering object travels with each event, is used only to match subscriptions,
  and is removed before delivery;
* a subscriber may subscribe to an event type only once the publisher has approved it;
* notifications are lightweight (event type, person, a pointer to the source), and the
  subscriber retrieves details from the source system if it needs them.

Delivery is by HTTPS webhook with retries, a stand-in for the queue and mailbox
channels a national service uses. Not an NHS England service.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

import httpx
from fastapi import BackgroundTasks, FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

EVENT_TYPES = {
    "hospital-admission": ("spr", "A person has been admitted to hospital (published by the shared care record via the SPR)."),
    "hospital-discharge": ("spr", "A person has been discharged from hospital."),
    "care-plan-patient-contribution": ("spr", "A person has added to their care plan in their own record."),
}


def _pairs(env: str, default: str) -> list[tuple[str, str]]:
    raw = os.getenv(env, default)
    return [tuple(x.split(":", 1)) for x in raw.split(",") if ":" in x]  # type: ignore[misc]


PUBLISHER_KEYS = dict(_pairs("EVENTS_PUBLISHERS", "spr:local-dev-publisher-key"))
APPROVALS = set(_pairs("EVENTS_APPROVALS", "ncc:hospital-admission,ncc:hospital-discharge,ncc:care-plan-patient-contribution"))
FILTER_KEYS = ("nhs_number", "registered_practice")
MAX_ATTEMPTS = 3

_lock = threading.Lock()
_db_path = os.path.join(os.getenv("EVENTS_DATA_DIR"), "events.db") if os.getenv("EVENTS_DATA_DIR") else ":memory:"
DB = sqlite3.connect(_db_path, check_same_thread=False)
DB.row_factory = sqlite3.Row
DB.executescript("""
CREATE TABLE IF NOT EXISTS subscription (id TEXT PRIMARY KEY, subscriber TEXT, event_type TEXT, criteria TEXT,
  endpoint TEXT, token TEXT, status TEXT, created_at TEXT, UNIQUE(subscriber, event_type));
CREATE TABLE IF NOT EXISTS event (id TEXT PRIMARY KEY, type TEXT, source TEXT, time TEXT, publisher TEXT,
  envelope TEXT, filtering TEXT, received_at TEXT);
CREATE TABLE IF NOT EXISTS delivery (id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT, subscription_id TEXT,
  attempts INTEGER, status TEXT, http_status INTEGER, detail TEXT, updated_at TEXT);
""")


def _now() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def _q(sql: str, args: tuple = ()) -> list[sqlite3.Row]:
    with _lock:
        cur = DB.execute(sql, args)
        DB.commit()
        return cur.fetchall()


def _send(endpoint: str, token: str, envelope: dict) -> int:
    r = httpx.post(endpoint, json=envelope, timeout=5.0,
                   headers={"X-Subscription-Token": token, "Content-Type": "application/cloudevents+json"})
    return r.status_code


SEND: Callable[[str, str, dict], int] = _send  # replaced in tests
RETRY_DELAY = 0.5


def _nhs_ok(v: str) -> bool:
    d = (v or "").replace(" ", "")
    if len(d) != 10 or not d.isdigit():
        return False
    chk = 11 - sum(int(x) * (10 - i) for i, x in enumerate(d[:9])) % 11
    chk = 0 if chk == 11 else chk
    return chk != 10 and chk == int(d[9])


def matches(criteria: dict, filtering: dict) -> bool:
    for key, allowed in criteria.items():
        if allowed and filtering.get(key) not in allowed:
            return False
    return True


def deliver(delivery_id: int) -> None:
    row = _q("SELECT d.*, s.endpoint, s.token, e.envelope FROM delivery d JOIN subscription s ON s.id = d.subscription_id "
             "JOIN event e ON e.id = d.event_id WHERE d.id = ?", (delivery_id,))
    if not row:
        return
    d = row[0]
    envelope = json.loads(d["envelope"])
    attempts = d["attempts"]
    status, http_status, detail = "failed", None, ""
    while attempts < MAX_ATTEMPTS:
        attempts += 1
        try:
            http_status = SEND(d["endpoint"], d["token"], envelope)
            if 200 <= http_status < 300:
                status, detail = "delivered", ""
                break
            detail = f"Subscriber returned HTTP {http_status}"
        except Exception as exc:  # network failure: record and retry
            detail = f"{exc.__class__.__name__}: {exc}"[:200]
        if attempts < MAX_ATTEMPTS:
            time.sleep(RETRY_DELAY * attempts)
    _q("UPDATE delivery SET attempts = ?, status = ?, http_status = ?, detail = ?, updated_at = ? WHERE id = ?",
       (attempts, status, http_status, detail, _now(), delivery_id))


app = FastAPI(title="Simulated event notification service", version="0.1.0",
              description="Publish and subscribe for health and care events, modelled on the Multicast Notification Service "
                          "pattern. Not an NHS England service.")
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
templates.env.globals.update(EVENT_TYPES=EVENT_TYPES, CATALOGUE_URL=os.getenv("CATALOGUE_PUBLIC_URL", ""))


def problem(text: str, status: int) -> JSONResponse:
    return JSONResponse({"error": text}, status_code=status)


@app.get("/healthz", include_in_schema=False)
def healthz():
    return {"status": "ok"}


@app.get("/event-types", tags=["Events"])
def event_types():
    return [{"type": t, "publisher": p, "description": d,
             "approved_subscribers": sorted(s for s, et in APPROVALS if et == t)} for t, (p, d) in EVENT_TYPES.items()]


@app.post("/subscriptions", tags=["Subscriptions"])
async def subscribe(request: Request):
    """Create or replace a subscription. The publisher must have approved the subscriber for the event type."""
    body = await request.json()
    subscriber, etype = body.get("subscriber", ""), body.get("event_type", "")
    if etype not in EVENT_TYPES:
        return problem(f"Unknown event type {etype}", 400)
    if (subscriber, etype) not in APPROVALS:
        return problem(f"{subscriber} has not been approved by the publisher for {etype}", 403)
    criteria = {k: list(v) for k, v in (body.get("criteria") or {}).items() if k in FILTER_KEYS}
    if not body.get("endpoint") or not body.get("token"):
        return problem("endpoint and token are required", 400)
    existing = _q("SELECT id FROM subscription WHERE subscriber = ? AND event_type = ?", (subscriber, etype))
    sid = existing[0]["id"] if existing else str(uuid.uuid4())
    _q("INSERT OR REPLACE INTO subscription VALUES (?,?,?,?,?,?,?,?)",
       (sid, subscriber, etype, json.dumps(criteria), body["endpoint"], body["token"], "active", _now()))
    return {"id": sid, "subscriber": subscriber, "event_type": etype, "criteria": criteria, "status": "active"}


@app.get("/subscriptions", tags=["Subscriptions"])
def list_subscriptions():
    return [{**dict(r), "criteria": json.loads(r["criteria"]), "token": "***"} for r in _q("SELECT * FROM subscription")]


@app.delete("/subscriptions/{sid}", tags=["Subscriptions"])
def unsubscribe(sid: str):
    _q("DELETE FROM subscription WHERE id = ?", (sid,))
    return {"deleted": sid}


@app.post("/events", tags=["Events"])
async def publish(request: Request, background: BackgroundTasks):
    """Publish a CloudEvents 1.0 event with a filtering object."""
    publisher = next((p for p, k in PUBLISHER_KEYS.items() if k == request.headers.get("x-publisher-key")), None)
    if not publisher:
        return problem("Unknown publisher key", 401)
    ev = await request.json()
    if ev.get("specversion") != "1.0" or not ev.get("id") or not ev.get("type") or not ev.get("source"):
        return problem("Not a CloudEvents 1.0 envelope (specversion, id, type and source are required)", 400)
    if EVENT_TYPES.get(ev["type"], (None,))[0] != publisher:
        return problem(f"{publisher} may not publish {ev['type']}", 403)
    filtering = ev.pop("filtering", {}) or {}
    if "nhs_number" in filtering and not _nhs_ok(filtering["nhs_number"]):
        return problem("filtering.nhs_number fails the Modulus 11 check", 400)
    if _q("SELECT id FROM event WHERE id = ?", (ev["id"],)):
        return {"id": ev["id"], "status": "duplicate", "deliveries": 0}
    _q("INSERT INTO event VALUES (?,?,?,?,?,?,?,?)", (ev["id"], ev["type"], ev["source"], ev.get("time", _now()), publisher,
                                                    json.dumps(ev), json.dumps(filtering), _now()))
    n = 0
    for s in _q("SELECT * FROM subscription WHERE event_type = ? AND status = 'active'", (ev["type"],)):
        if matches(json.loads(s["criteria"]), filtering):
            _q("INSERT INTO delivery (event_id, subscription_id, attempts, status, updated_at) VALUES (?,?,0,'pending',?)",
               (ev["id"], s["id"], _now()))
            did = _q("SELECT max(id) AS id FROM delivery")[0]["id"]
            background.add_task(deliver, did)
            n += 1
    return {"id": ev["id"], "status": "accepted", "deliveries": n}


@app.get("/events", tags=["Events"])
def list_events(limit: int = 100):
    rows = _q("SELECT * FROM event ORDER BY received_at DESC, rowid DESC LIMIT ?", (limit,))
    return [{**json.loads(r["envelope"]), "_delivered": json.loads(r["envelope"]), "_filtering": json.loads(r["filtering"]),
             "_received_at": r["received_at"],
             "_deliveries": [dict(d) for d in _q("SELECT * FROM delivery WHERE event_id = ?", (r["id"],))]} for r in rows]


@app.post("/deliveries/{did}/retry", include_in_schema=False)
def retry(did: int, background: BackgroundTasks):
    _q("UPDATE delivery SET attempts = 0, status = 'pending' WHERE id = ?", (did,))
    background.add_task(deliver, did)
    return RedirectResponse("/", status_code=303)


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def console(request: Request):
    subs = list_subscriptions()
    events = list_events(60)
    counts = {s: _q("SELECT count(*) AS n FROM delivery WHERE status = ?", (s,))[0]["n"] for s in ("delivered", "failed", "pending")}
    return templates.TemplateResponse(request, "console.html", {"subs": subs, "events": events, "counts": counts,
                                                                "types": event_types()})
