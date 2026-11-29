"""Persistence for what the simulated SPR receives at run time.

The synthetic base content is regenerated deterministically at start-up. What
arrives afterwards (care plans contributed by the neighbourhood team, the person's
own contributions, and hospital events) is written to SQLite so that it survives a
restart. In Docker the database sits on a named volume; without SPR_DATA_DIR it is
held in memory.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading

_lock = threading.Lock()
_path = os.path.join(os.getenv("SPR_DATA_DIR"), "spr.db") if os.getenv("SPR_DATA_DIR") else ":memory:"
_db = sqlite3.connect(_path, check_same_thread=False)
_db.executescript("""
CREATE TABLE IF NOT EXISTS careplan (nhs TEXT PRIMARY KEY, resource TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS added_resource (id TEXT PRIMARY KEY, nhs TEXT NOT NULL, rtype TEXT NOT NULL, resource TEXT NOT NULL);
""")


def persistent() -> bool:
    return _path != ":memory:"


def save_careplan(nhs: str, resource: dict) -> None:
    with _lock:
        _db.execute("INSERT OR REPLACE INTO careplan VALUES (?, ?)", (nhs, json.dumps(resource)))
        _db.commit()


def save_resource(nhs: str, resource: dict) -> None:
    with _lock:
        _db.execute("INSERT OR REPLACE INTO added_resource VALUES (?, ?, ?, ?)",
                    (resource["id"], nhs, resource["resourceType"], json.dumps(resource)))
        _db.commit()


def load_careplans() -> dict[str, dict]:
    with _lock:
        return {nhs: json.loads(r) for nhs, r in _db.execute("SELECT nhs, resource FROM careplan")}


def load_resources() -> list[tuple[str, dict]]:
    with _lock:
        return [(nhs, json.loads(r)) for nhs, r in _db.execute("SELECT nhs, resource FROM added_resource")]


def clear() -> None:
    """For tests only."""
    with _lock:
        _db.execute("DELETE FROM careplan")
        _db.execute("DELETE FROM added_resource")
        _db.commit()
