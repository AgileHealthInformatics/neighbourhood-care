"""Publishes lightweight events from the SPR to the event notification service."""
from __future__ import annotations

import os
import uuid
from datetime import datetime
from typing import Optional

import httpx

BASE_URL = os.getenv("EVENTS_BASE_URL", "").rstrip("/")
PUBLISHER_KEY = os.getenv("EVENTS_PUBLISHER_KEY", "local-dev-publisher-key")
SPR_PUBLIC_URL = os.getenv("SPR_SELF_URL", "http://spr:8100").rstrip("/")
_client: Optional[httpx.Client] = None


def set_client(client: Optional[httpx.Client]) -> None:
    global _client
    _client = client


def enabled() -> bool:
    return bool(BASE_URL) or _client is not None


def _http() -> httpx.Client:
    global _client
    if _client is None:
        _client = httpx.Client(base_url=BASE_URL, timeout=4.0)
    return _client


def publish(event_type: str, nhs: str, practice: str, source: str, subject: str, dataref: str) -> tuple[bool, str]:
    """Send a CloudEvents 1.0 envelope. Returns (ok, detail)."""
    if not enabled():
        return False, "No event notification service configured"
    envelope = {
        "specversion": "1.0", "id": str(uuid.uuid4()), "type": event_type, "source": source,
        "time": datetime.now().astimezone().replace(microsecond=0).isoformat(), "subject": subject,
        "datacontenttype": "application/json", "dataref": f"{SPR_PUBLIC_URL}/fhir/{subject}",
        "data": {"nhs_number": nhs},
        "filtering": {"nhs_number": nhs, "registered_practice": practice},
    }
    try:
        r = _http().post("/events", json=envelope, headers={"X-Publisher-Key": PUBLISHER_KEY})
    except httpx.HTTPError as exc:
        return False, f"Event service unavailable ({exc.__class__.__name__})"
    if r.status_code == 200:
        body = r.json()
        return True, f"Published {event_type}; {body.get('deliveries', 0)} subscriber(s) matched"
    return False, f"Event service refused the event: {r.text[:120]}"
