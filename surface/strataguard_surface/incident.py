"""Offline document retrieval and evidence-bound reports for bench drills."""

from __future__ import annotations

import json
import os
import re
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cached_property
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from strataguard_surface.protocol import BlackboxRecord, inspect_chain


@dataclass(frozen=True)
class Reference:
    title: str
    url: str
    summary: str
    text: str

    @cached_property
    def terms(self) -> set[str]:
        return set(re.findall(r"[a-z0-9]+", self.text.lower()))


REFERENCES = (
    Reference(
        "MSHA · Responding to a Mine Emergency, PDF p. 61",
        "https://arlweb.msha.gov/REGS/complian/guides/ig-110.pdf#page=61",
        "Training reference for site-specific emergency plans and command-center coordination.",
        "shock impact sos motionless incident rescue communications emergency plan map",
    ),
    Reference(
        "DGMS · Coal Mines Regulations, PDF p. 92",
        "https://www.dgms.gov.in/writereaddata/UploadFile/CoalMinesRegulation2017.pdf#page=92",
        "Indian regulatory reference for reporting inflammable gas and mine-specific requirements.",
        "methane ch4 mq4 gas surge ventilation dgms plan",
    ),
    Reference(
        "OSHA · Method 1026, PDF p. 1",
        "https://www.osha.gov/sites/default/files/methods/osha-1026.pdf#page=1",
        "OSHA Method 1026 lists a U.S. general-industry CO limit of 50 ppm as an 8-hour TWA. The prototype supplies raw counts.",
        "carbon monoxide co mq7 wobble exposure calibration ppm sensor",
    ),
    Reference(
        "MSHA · Advanced Mine Rescue Training, PDF p. 29",
        "https://www.msha.gov/sites/default/files/Training_Education/Final%20-%20IG%20115%20Mine%20Rescue%20Guide.pdf#page=29",
        "Training material on mine gas detection and approved instrumentation.",
        "methane ch4 mq4 gas carbon monoxide co mq7 detector rescue",
    ),
)

ALERTS = (
    ("MQ-4 surge", "methane ch4 mq4 gas surge"),
    ("CO + wobble", "carbon monoxide co mq7 wobble"),
    ("Shock", "shock impact"),
    ("Motionless SOS", "sos motionless rescue communications"),
)


def load_references() -> tuple[Reference, ...]:
    directory = os.getenv("STRATAGUARD_SOP_DIR")
    if not directory:
        return REFERENCES

    from pypdf import PdfReader

    root = Path(directory).resolve()
    manifest = json.loads((root / "sources.json").read_text(encoding="utf-8"))
    pages = list(REFERENCES)
    for filename, source in manifest.items():
        path = (root / filename).resolve()
        url = urlsplit(source["url"])
        if not path.is_relative_to(root) or path.suffix.lower() != ".pdf":
            raise ValueError("SOP sources must be PDFs inside STRATAGUARD_SOP_DIR")
        if url.scheme != "https" or not url.hostname:
            raise ValueError("SOP citations must be HTTPS URLs")
        for number, page in enumerate(PdfReader(path).pages, start=1):
            content = " ".join((page.extract_text() or "").split())
            if content:
                pages.append(Reference(
                    f"{source['title']} · PDF p. {number}",
                    f"{url._replace(fragment='').geturl()}#page={number}",
                    "Locally indexed reference page.",
                    content,
                ))
    return tuple(pages)


def retrieve(references: tuple[Reference, ...], query: str) -> list[dict[str, str]]:
    words = set(re.findall(r"[a-z0-9]+", query.lower()))
    matched = [item for item in references if len(words & item.terms) > 0]
    ranked = sorted(matched, key=lambda item: -len(words & item.terms))
    return [
        {"title": item.title, "url": item.url, "summary": item.summary}
        for item in ranked[:3]
    ]


def build_incident(
    entry: dict[str, Any] | None,
    records: list[BlackboxRecord],
    origin: str,
    references: tuple[Reference, ...],
    now_ms: int,
) -> dict[str, Any]:
    valid, _, broken, reason = inspect_chain(records)
    fresh = bool(entry and now_ms - entry["received_at_ms"] < 15_000)
    checklist = []
    sources: list[dict[str, str]] = []
    query = "incident plan"
    if entry:
        packet = entry["packet"]
        active = [alert for bit, alert in enumerate(ALERTS) if packet["alert_flags"] & (1 << bit)]
        source = "Simulated" if entry["demo"] else "BLE"
        flags = ", ".join(label for label, _ in active) or "no active alert flags"
        summary = f"{source} node {packet['node_id']:08X} · {flags}"
        if entry["rssi"] is not None:
            summary += f" · {entry['rssi']} dBm at {entry['receiver_id'] or 'scanner'}"
        if not fresh:
            summary += " · last observation is stale"
        elif active:
            query += " " + " ".join(terms for _, terms in active)
            sources = retrieve(references, query)
            checklist.append("Record the node ID, alert flags and last surface reception time in the exercise log.")
            if packet["alert_flags"] & 3:
                checklist.append("Record gas sensor values as raw trends. Compare them with the approved instrument record for the exercise.")
            if packet["alert_flags"] & 12:
                checklist.append("Pass the reported node and last receiver to the exercise coordinator for an identity and status check.")
            if sources:
                for src in sources:
                    checklist.append(f"Consult {src['title']}: {src['summary']}")
            else:
                checklist.append("Review the site emergency plan with the exercise coordinator and record decisions and their source.")
    else:
        summary = "Waiting for BLE telemetry."
    if origin == "demo":
        summary += " · simulated blackbox"
    if records:
        summary += f" · {reason}"
    return {
        "summary": summary,
        "checklist": checklist,
        "sources": sources if checklist else [],
        "verified_count": len(records) if valid else broken,
        "chain_reason": reason,
        "origin": origin,
        "fresh": fresh,
    }


def choose_report_focus(incident: dict) -> str | None:
    """An optional local model may highlight only an existing reference."""
    model = os.getenv("STRATAGUARD_OLLAMA_MODEL")
    sources = incident["sources"]
    if not model or not sources:
        return None
    request = urllib.request.Request(
        "http://127.0.0.1:11434/api/generate",
        data=json.dumps({
            "model": model,
            "system": "Select the most relevant reference number for this bench incident. Return JSON with a single reference integer.",
            "prompt": json.dumps({
                "incident": incident["summary"],
                "references": [dict(source, number=number) for number, source in enumerate(sources)],
            }),
            "stream": False,
            "format": "json",
        }).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            selection = json.loads(json.load(response)["response"])["reference"]
        if type(selection) is int and 0 <= selection < len(sources):
            return sources[selection]["title"]
    except (OSError, KeyError, TypeError, ValueError):
        pass
    return None


def render_report(
    incident: dict[str, Any],
    entry: dict[str, Any] | None,
    records: list[BlackboxRecord],
    generated_ms: int,
) -> str:
    generated = datetime.fromtimestamp(generated_ms / 1000, tz=UTC).isoformat()
    lines = [
        "STRATAGUARD · BENCH INCIDENT REPORT",
        f"Generated at surface: {generated}",
        incident["summary"],
        "",
        "Exercise checklist",
        *[f"- {step}" for step in incident["checklist"]],
        "",
        "Blackbox evidence",
        f"Source: {incident['origin']}. Chain result: {incident['chain_reason']}.",
        "The log carries no node ID. Its records cannot be assigned to the BLE node from this data.",
        "Uploaded timestamps are firmware milliseconds since boot. Demo timestamps are synthetic UTC milliseconds.",
    ]
    for record in records[:incident["verified_count"]]:
        lines.append(json.dumps(record.model_dump(), ensure_ascii=False))
    if entry:
        lines += ["", "Surface BLE observation", json.dumps(entry, ensure_ascii=False)]
    lines += ["", "Retrieved references"]
    if focus := choose_report_focus(incident):
        lines.append(f"Local model highlighted: {focus}")
    for source in incident["sources"]:
        lines.append(f"- {source['title']}: {source['url']}")
    return "\n".join(lines) + "\n"
