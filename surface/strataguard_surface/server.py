"""FastAPI server for StrataGuard Surface telemetry and blackbox verification."""

from __future__ import annotations

import base64
import binascii
import os
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from strataguard_surface.incident import build_incident, load_references, render_report
from strataguard_surface.monitor import Monitor, OperatorReport, ZONES
from strataguard_surface.protocol import (
    GENESIS_HASH,
    BlackboxRecord,
    PacketError,
    SurvivalPacket,
    compute_record_hash,
    decode_packet,
    encode_packet,
    inspect_chain,
    verify_chain,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"
RECEIVERS = ZONES


class ReceiverMetadata(BaseModel):
    rssi: int | None = Field(default=None, strict=True, ge=-127, le=20)
    receiver_id: str | None = Field(default=None, max_length=40, pattern=r"^[a-z0-9_-]+$")
    demo: bool = Field(default=False, strict=True)


@dataclass
class SurfaceState:
    """In-memory state for blackbox logs and latest BLE telemetry."""

    records: list[BlackboxRecord] = field(default_factory=list)
    latest_ble: dict[str, Any] | None = None
    latest_alert: dict[str, Any] | None = None
    alert_history: list[dict[str, Any]] = field(default_factory=list)
    ble_packets_received: int = 0
    observations: dict[tuple[int, str | None], dict[str, Any]] = field(default_factory=dict)
    record_origin: str = "empty"


def _build_demo_chain() -> list[BlackboxRecord]:
    """Create a valid 5-record SHA-256 hash-chained blackbox log for standalone demos."""
    now_ms = int(time.time() * 1000)
    samples = [
        ("BOOT_OK", 1010, "STATIC"),
        ("BASELINE_CHECK", 1025, "STATIC"),
        ("MQ4_ELEVATED", 1180, "STATIC"),
        ("MODE_HANDHELD", 1420, "HANDHELD"),
        ("IMPACT_EVENT", 2850, "HANDHELD"),
    ]
    records: list[BlackboxRecord] = []
    prev_hash = GENESIS_HASH
    for idx, (event_type, peak_g_mg, mode) in enumerate(samples):
        ts = now_ms + idx * 1500
        digest = compute_record_hash(
            index=idx,
            timestamp_ms=ts,
            event_type=event_type,
            peak_g_mg=peak_g_mg,
            mode=mode,
            prev_hash=prev_hash,
        )
        records.append(
            BlackboxRecord(
                index=idx,
                timestamp_ms=ts,
                event_type=event_type,
                peak_g_mg=peak_g_mg,
                mode=mode,
                prev_hash=prev_hash,
                hash=digest,
            )
        )
        prev_hash = digest
    return records


def _decode_ble_payload(payload: dict[str, Any]) -> tuple[SurvivalPacket, bytes]:
    """Parse hex, base64, or decoded JSON fields into a validated SurvivalPacket."""
    if "hex" in payload:
        raw_hex = payload["hex"]
        if not isinstance(raw_hex, str) or not raw_hex.strip():
            raise HTTPException(status_code=400, detail="Invalid hex payload: must be a non-empty string")
        hex_str = raw_hex.strip().replace(" ", "")
        if hex_str.lower().startswith("0x"):
            hex_str = hex_str[2:]
        try:
            raw = bytes.fromhex(hex_str)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"Invalid hex payload: {exc}") from exc
        try:
            return decode_packet(raw), raw
        except PacketError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    if "base64" in payload:
        raw_b64 = payload["base64"]
        if not isinstance(raw_b64, str) or not raw_b64.strip():
            raise HTTPException(status_code=400, detail="Invalid base64 payload: must be a non-empty string")
        b64_str = raw_b64.strip()
        try:
            raw = base64.b64decode(b64_str, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise HTTPException(status_code=400, detail=f"Invalid base64 payload: {exc}") from exc
        try:
            return decode_packet(raw), raw
        except PacketError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    packet_dict = payload.get("packet", payload)
    if not isinstance(packet_dict, dict):
        raise HTTPException(status_code=400, detail="Invalid packet payload format")

    try:
        packet = SurvivalPacket.model_validate(packet_dict)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors()) from exc

    raw = encode_packet(packet)
    try:
        decoded = decode_packet(raw)
    except PacketError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if packet.crc16 is not None and packet.crc16 != decoded.crc16:
        raise HTTPException(
            status_code=400,
            detail=f"CRC mismatch: expected 0x{decoded.crc16:04X}, got 0x{packet.crc16:04X}",
        )
    return decoded, raw


def create_app(history_path: str | Path = ":memory:") -> FastAPI:
    """Create and configure the StrataGuard Surface FastAPI application."""
    state = SurfaceState()
    monitor = Monitor(history_path)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        try:
            yield
        finally:
            monitor.close()

    application = FastAPI(title="StrataGuard Surface", version="0.1.0", lifespan=lifespan)
    references = load_references()
    application.state.surface = state
    application.mount("/assets", StaticFiles(directory=STATIC_DIR), name="assets")

    @application.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @application.get("/monitor.js", include_in_schema=False)
    async def monitor_script() -> FileResponse:
        return FileResponse(STATIC_DIR / "monitor.js")

    @application.get("/monitor.css", include_in_schema=False)
    async def monitor_style() -> FileResponse:
        return FileResponse(STATIC_DIR / "monitor.css")

    @application.get("/api/monitor")
    async def observations() -> dict[str, Any]:
        return monitor.snapshot()

    @application.post("/api/monitor/reports", status_code=201)
    async def report_event(report: OperatorReport) -> dict[str, int]:
        now = int(time.time() * 1000)
        if report.occurred_at_ms > now:
            raise HTTPException(status_code=422, detail="Incident time must be in the past.")
        event = {**report.model_dump(), "received_at_ms": now, "source": "Operator"}
        with monitor.db:
            return {"id": monitor.insert(event)}

    @application.get("/api/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "service": "strataguard-surface",
            "record_count": len(state.records),
            "ble_packets_received": state.ble_packets_received,
        }

    @application.post("/api/sync")
    async def sync_logs(records: list[BlackboxRecord]) -> dict[str, Any]:
        state.records = [rec.model_copy() for rec in records]
        state.record_origin = "uploaded" if records else "empty"
        is_valid, broken_index, reason = verify_chain(state.records)
        return {
            "count": len(state.records),
            "is_valid": is_valid,
            "broken_index": broken_index,
            "reason": reason,
        }

    @application.get("/api/logs")
    async def get_logs() -> dict[str, Any]:
        is_valid, broken_index, broken_position, reason = inspect_chain(state.records)
        return {
            "records": [rec.model_dump() for rec in state.records],
            "count": len(state.records),
            "is_valid": is_valid,
            "broken_index": broken_index,
            "broken_position": broken_position,
            "origin": state.record_origin,
            "reason": reason,
        }

    @application.post("/api/tamper-simulate")
    async def tamper_simulate(
        index: int | None = Query(default=None),
        body: dict[str, Any] | None = Body(default=None),
    ) -> dict[str, Any]:
        if not state.records:
            raise HTTPException(
                status_code=400,
                detail="No blackbox records stored to tamper",
            )

        target_index = index
        if target_index is None and body and "index" in body:
            target_index = int(body["index"])
        if target_index is None:
            target_index = len(state.records) // 2

        if target_index < 0 or target_index >= len(state.records):
            raise HTTPException(
                status_code=404,
                detail=f"Record index {target_index} out of range",
            )

        state.records[target_index].peak_g_mg += 1500
        is_valid, broken_index, reason = verify_chain(state.records)
        return {
            "tampered_index": target_index,
            "new_peak_g_mg": state.records[target_index].peak_g_mg,
            "is_valid": is_valid,
            "broken_index": broken_index,
            "reason": reason,
        }

    @application.post("/api/ble/ingest")
    async def ble_ingest(payload: dict[str, Any]) -> dict[str, Any]:
        try:
            metadata = ReceiverMetadata.model_validate(payload)
        except ValidationError as exc:
            raise HTTPException(status_code=422, detail="Invalid BLE receiver metadata") from exc
        packet, raw = _decode_ble_payload(payload)
        received_at_ms = int(time.time() * 1000)
        entry = {
            "received_at_ms": received_at_ms,
            "raw_hex": raw.hex(),
            "packet": packet.to_telemetry_dict(),
            **metadata.model_dump(),
        }
        monitor.observe(entry)
        state.latest_ble = entry
        if packet.alert_flags & 0x0F:
            state.latest_alert = entry
            state.alert_history.append(entry)
            if len(state.alert_history) > 64:
                del state.alert_history[0]
        elif (
            state.latest_alert is not None
            and state.latest_alert["packet"]["node_id"] == packet.node_id
        ):
            state.latest_alert = max(
                (item for item in monitor.latest.values()
                 if item["packet"]["alert_flags"] & 0x0F
                 and received_at_ms - item["received_at_ms"] < 15_000),
                key=lambda item: item["received_at_ms"],
                default=None,
            )
        state.ble_packets_received += 1
        if not metadata.demo:
            key = (packet.node_id, metadata.receiver_id)
            state.observations.pop(key, None)
            state.observations[key] = entry
            # shortcut: retain 64 recent node/receiver pairs for the bench map.
            if len(state.observations) > 64:
                del state.observations[next(iter(state.observations))]
        return {"status": "ingested", **entry}

    @application.get("/api/ble/latest")
    async def ble_latest() -> dict[str, Any]:
        if state.latest_ble is None:
            return {"status": "no_data", "packet": None}
        return {"status": "ok", **state.latest_ble}

    @application.get("/api/tunnel")
    async def tunnel() -> dict[str, Any]:
        now_ms = int(time.time() * 1000)
        return {
            "receivers": RECEIVERS,
            "observations": [
                entry for entry in state.observations.values()
                if now_ms - entry["received_at_ms"] < 15_000
            ],
        }

    @application.get("/api/incident")
    async def incident() -> dict[str, Any]:
        return build_incident(
            state.latest_alert or state.latest_ble,
            state.records, state.record_origin, references, int(time.time() * 1000),
        )

    @application.get("/api/incident/report")
    async def incident_report() -> PlainTextResponse:
        now_ms = int(time.time() * 1000)
        entry = state.latest_alert or state.latest_ble
        records = [record.model_copy() for record in state.records]
        details = build_incident(entry, records, state.record_origin, references, now_ms)
        report = await run_in_threadpool(render_report, details, entry, records, now_ms)
        return PlainTextResponse(
            report,
            headers={
                "Content-Disposition": 'attachment; filename="strataguard-incident.txt"',
                "Cache-Control": "no-store",
            },
        )

    @application.post("/api/demo/seed")
    async def demo_seed() -> dict[str, Any]:
        state.records = _build_demo_chain()
        state.record_origin = "demo"
        is_valid, broken_index, reason = verify_chain(state.records)
        return {
            "count": len(state.records),
            "is_valid": is_valid,
            "broken_index": broken_index,
            "reason": reason,
        }

    @application.post("/api/reset")
    async def reset_state() -> dict[str, str]:
        monitor.latest.clear()
        monitor.starts.clear()
        state.records.clear()
        state.latest_ble = None
        state.latest_alert = None
        state.alert_history.clear()
        state.ble_packets_received = 0
        state.observations.clear()
        state.record_origin = "empty"
        return {"status": "reset"}

    return application


app = create_app(os.environ.get("DHUMAJANA_HISTORY", "dhumajana.sqlite"))


def main() -> None:
    """Run the StrataGuard Surface uvicorn server."""
    import uvicorn

    uvicorn.run(
        "strataguard_surface.server:app",
        host="0.0.0.0",
        port=8000,
        reload=False,
    )


if __name__ == "__main__":
    main()
