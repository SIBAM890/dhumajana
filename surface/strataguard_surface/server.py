"""FastAPI server for StrataGuard Surface telemetry and blackbox verification."""

from __future__ import annotations

import base64
import binascii
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import ValidationError

from strataguard_surface.protocol import (
    GENESIS_HASH,
    BlackboxRecord,
    Mode,
    PacketError,
    SurvivalPacket,
    compute_record_hash,
    decode_packet,
    encode_packet,
    verify_chain,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"


@dataclass
class SurfaceState:
    """In-memory state for blackbox logs and latest BLE telemetry."""

    records: list[BlackboxRecord] = field(default_factory=list)
    latest_ble: dict[str, Any] | None = None
    ble_packets_received: int = 0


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
        hex_str = str(payload["hex"]).strip().replace(" ", "")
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
        b64_str = str(payload["base64"]).strip()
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
    if packet.crc16 is not None:
        decoded = decode_packet(raw)
        if packet.crc16 != decoded.crc16:
            raise HTTPException(
                status_code=400,
                detail=f"CRC mismatch: expected 0x{decoded.crc16:04X}, got 0x{packet.crc16:04X}",
            )
    return decode_packet(raw), raw


def create_app() -> FastAPI:
    """Create and configure the StrataGuard Surface FastAPI application."""
    application = FastAPI(title="StrataGuard Surface", version="0.1.0")
    state = SurfaceState()
    application.state.surface = state

    @application.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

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
        is_valid, broken_index, reason = verify_chain(state.records)
        return {
            "count": len(state.records),
            "is_valid": is_valid,
            "broken_index": broken_index,
            "reason": reason,
        }

    @application.get("/api/logs")
    async def get_logs() -> dict[str, Any]:
        is_valid, broken_index, reason = verify_chain(state.records)
        return {
            "records": [rec.model_dump() for rec in state.records],
            "count": len(state.records),
            "is_valid": is_valid,
            "broken_index": broken_index,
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
        packet, raw = _decode_ble_payload(payload)
        received_at_ms = int(time.time() * 1000)
        entry = {
            "received_at_ms": received_at_ms,
            "raw_hex": raw.hex(),
            "packet": packet.to_telemetry_dict(),
        }
        state.latest_ble = entry
        state.ble_packets_received += 1
        return {"status": "ingested", **entry}

    @application.get("/api/ble/latest")
    async def ble_latest() -> dict[str, Any]:
        if state.latest_ble is None:
            return {"status": "no_data", "packet": None}
        return {"status": "ok", **state.latest_ble}

    @application.post("/api/demo/seed")
    async def demo_seed() -> dict[str, Any]:
        state.records = _build_demo_chain()
        is_valid, broken_index, reason = verify_chain(state.records)
        return {
            "count": len(state.records),
            "is_valid": is_valid,
            "broken_index": broken_index,
            "reason": reason,
        }

    @application.post("/api/reset")
    async def reset_state() -> dict[str, str]:
        state.records.clear()
        state.latest_ble = None
        state.ble_packets_received = 0
        return {"status": "reset"}

    return application


app = create_app()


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
