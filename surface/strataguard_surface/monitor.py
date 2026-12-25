"""Surface observations and durable event history for the operator display."""

import json
import sqlite3
import time
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ZONES = ("portal", "crosscut", "face")
FRESH_MS = 15_000
EVENTS = {1: "mq4", 2: "co", 4: "shock", 8: "sos"}


class OperatorReport(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    kind: Literal["release", "collapse"]
    receiver_id: Literal["portal", "crosscut", "face", "unmapped"]
    location: str = Field(min_length=3, max_length=100)
    reporter: str = Field(min_length=2, max_length=60)
    notes: str = Field(min_length=3, max_length=400)
    occurred_at_ms: int = Field(strict=True, gt=0)


class Monitor:
    def __init__(self, path: Path | str):
        self.path = path
        self._connection = None
        self.latest = {}
        self.starts = {}

    @property
    def db(self) -> sqlite3.Connection:
        if self._connection is None:
            db = sqlite3.connect(self.path, check_same_thread=False)
            db.execute("""CREATE TABLE IF NOT EXISTS incidents (
                id INTEGER PRIMARY KEY, occurred INTEGER NOT NULL, data TEXT NOT NULL
            )""")
            db.execute("CREATE INDEX IF NOT EXISTS by_time ON incidents(occurred)")
            self._connection = db
        return self._connection

    def close(self):
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    def insert(self, event):
        cursor = self.db.execute("INSERT INTO incidents(occurred, data) VALUES (?, ?)",
                                 (event["occurred_at_ms"], json.dumps(event)))
        return cursor.lastrowid

    @staticmethod
    def rank(reading):
        strength = reading["rssi"]
        return reading["receiver_id"] in ZONES, strength if strength is not None else -128

    def observe(self, entry):
        if entry["demo"]:
            return
        packet = entry["packet"]
        node = packet["node_id"]
        now = entry["received_at_ms"]
        last = self.latest.get(node)
        if last and now - last["received_at_ms"] < FRESH_MS:
            previous = last["packet"]
            if packet["seq"] == previous["seq"] and packet["uptime_s"] == previous["uptime_s"]:
                # Multiple receivers may forward one advertisement. Prefer a mapped
                # observation, then the strongest signal for this same frame.
                if self.rank(entry) > self.rank(last) and entry["raw_hex"] == last["raw_hex"]:
                    improved = {**last, "receiver_id": entry["receiver_id"], "rssi": entry["rssi"]}
                    with self.db:
                        for kind, event_id in self.starts[node].items():
                            event = self.event(improved, kind)
                            self.db.execute("UPDATE incidents SET data=? WHERE id=?",
                                            (json.dumps(event), event_id))
                    self.latest[node] = improved
                return
            restarted = packet["uptime_s"] < previous["uptime_s"] and packet["seq"] <= 1
            if packet["seq"] < previous["seq"] and not restarted:
                return
            continued = packet["uptime_s"] >= previous["uptime_s"]
        else:
            continued = False

        flags = last["packet"]["alert_flags"] if continued else 0
        rising = packet["alert_flags"] & ~flags
        with self.db:
            started = {kind: self.insert(self.event(entry, kind))
                       for bit, kind in EVENTS.items() if rising & bit}
        self.starts[node] = started
        self.latest[node] = entry

    @staticmethod
    def event(entry, kind):
        return {**entry, "occurred_at_ms": entry["received_at_ms"], "kind": kind, "source": "BLE"}

    def snapshot(self):
        rows = self.db.execute("SELECT id, data FROM incidents ORDER BY occurred DESC, id DESC LIMIT 1001")
        events = [dict(json.loads(data), id=key) for key, data in rows]
        return {
            "now": int(time.time() * 1000),
            "fresh_ms": FRESH_MS,
            "nodes": list(self.latest.values()),
            "events": events[:1000],
            "truncated": len(events) > 1000,
        }

