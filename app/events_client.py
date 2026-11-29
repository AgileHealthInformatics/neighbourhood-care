"""Subscriber side of the event notification service.

At start-up the neighbourhood application subscribes to hospital admission and
discharge events, and to patients' own care plan contributions, for everyone
registered with the neighbourhood's GP practices. Events are lightweight: the
application acts on the event type and the person, and does not fetch clinical
detail with system credentials. Practitioners see the detail when they open the
record through their own legitimate relationship.
"""
from __future__ import annotations

import os
import time
from datetime import datetime
from typing import Optional

import httpx

BASE_URL = os.getenv("EVENTS_BASE_URL", "").rstrip("/")
CALLBACK_URL = os.getenv("EVENTS_CALLBACK_URL", "http://app:8000/events/inbox")
TOKEN = os.getenv("EVENTS_SUBSCRIPTION_TOKEN", "local-dev-subscription-token")
SUBSCRIBER = "ncc"
EVENT_TYPES = ["hospital-admission", "hospital-discharge", "care-plan-patient-contribution"]
STATUS: dict = {"registered_at": None, "subscriptions": [], "error": ""}
_client: Optional[httpx.Client] = None


def set_client(client: Optional[httpx.Client]) -> None:
    global _client
    _client = client


def enabled() -> bool:
    return bool(BASE_URL) or _client is not None


def subscribe(practices: list[str], attempts: int = 5) -> None:
    """Create or refresh one subscription per event type, scoped to the neighbourhood's practices."""
    if not enabled():
        return
    c = _client or httpx.Client(base_url=BASE_URL, timeout=4.0)
    for attempt in range(attempts):
        try:
            subs = []
            for et in EVENT_TYPES:
                r = c.post("/subscriptions", json={"subscriber": SUBSCRIBER, "event_type": et,
                                                   "criteria": {"registered_practice": practices},
                                                   "endpoint": CALLBACK_URL, "token": TOKEN})
                r.raise_for_status()
                subs.append(r.json())
            STATUS.update(registered_at=datetime.now().replace(microsecond=0), subscriptions=subs, error="")
            return
        except httpx.HTTPError as exc:
            STATUS["error"] = f"Could not subscribe ({exc.__class__.__name__}); attempt {attempt + 1} of {attempts}"
            time.sleep(min(2 * (attempt + 1), 6) if _client is None else 0)
