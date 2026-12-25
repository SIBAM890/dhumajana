"""Async BLE advertisement scanner for StrataGuard SurvivalPacket broadcasts."""

from __future__ import annotations

import argparse
import asyncio
import json
import struct
import urllib.error
import urllib.request
from typing import Any, Callable, Mapping

from strataguard_surface.protocol import (
    MAGIC,
    PACKET_SIZE,
    PacketError,
    SurvivalPacket,
    decode_packet,
)

try:
    from bleak import BleakScanner
except ImportError:  # pragma: no cover - optional runtime dependency
    BleakScanner = None  # type: ignore[assignment,misc]

MAGIC_LE_PREFIX = struct.pack("<H", MAGIC)


def extract_survival_packet(
    manufacturer_data: Mapping[int, bytes] | None = None,
    service_data: Mapping[str, bytes] | None = None,
) -> tuple[SurvivalPacket, bytes] | None:
    """Extract and validate a 28-byte SurvivalPacket from BLE advertisement data."""
    candidates: list[bytes] = []

    if manufacturer_data:
        for company_id, payload in manufacturer_data.items():
            if len(payload) == PACKET_SIZE and payload.startswith(MAGIC_LE_PREFIX):
                candidates.append(payload)
            elif company_id == MAGIC and len(payload) == PACKET_SIZE - 2:
                candidates.append(MAGIC_LE_PREFIX + payload)

    if service_data:
        for payload in service_data.values():
            if len(payload) == PACKET_SIZE and payload.startswith(MAGIC_LE_PREFIX):
                candidates.append(payload)

    for raw in candidates:
        try:
            return decode_packet(raw), raw
        except PacketError:
            continue
    return None


def post_packet_to_server(
    server_url: str, raw: bytes, rssi: int | None = None, receiver_id: str | None = None
) -> dict[str, Any]:
    """Post a raw 28-byte SurvivalPacket as hex to the StrataGuard Surface server."""
    url = f"{server_url.rstrip('/')}/api/ble/ingest"
    body = json.dumps({"hex": raw.hex(), "rssi": rssi, "receiver_id": receiver_id}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5.0) as resp:
        return json.loads(resp.read().decode("utf-8"))


async def scan_loop(
    server_url: str | None = "http://127.0.0.1:8000",
    stdout_only: bool = False,
    duration_s: float | None = None,
    on_packet: Callable[[SurvivalPacket, bytes], None] | None = None,
    receiver_id: str | None = None,
) -> None:
    """Run async bleak scanner for StrataGuard BLE advertisements."""
    if BleakScanner is None:
        raise RuntimeError(
            "bleak is not installed. Install with `pip install bleak` to enable BLE scanning."
        )

    last_seq_by_node: dict[int, tuple[int, int]] = {}
    pending: asyncio.Queue[tuple[SurvivalPacket, bytes, int | None]] = asyncio.Queue(maxsize=32)

    def _detection_callback(device: Any, adv_data: Any) -> None:
        extracted = extract_survival_packet(
            manufacturer_data=getattr(adv_data, "manufacturer_data", None),
            service_data=getattr(adv_data, "service_data", None),
        )
        if extracted is None:
            return

        packet, raw = extracted
        prev = last_seq_by_node.get(packet.node_id)
        if packet.seq == 1 and prev is not None and prev[1] > packet.uptime_s:
            last_seq_by_node.pop(packet.node_id, None)
            prev = None
        if prev is not None and prev[0] == packet.seq:
            return
        last_seq_by_node[packet.node_id] = (packet.seq, packet.uptime_s)

        if on_packet is not None:
            on_packet(packet, raw)

        telemetry = packet.to_telemetry_dict()
        telemetry["address"] = getattr(device, "address", None)
        telemetry["rssi"] = getattr(adv_data, "rssi", None)

        if stdout_only or not server_url:
            print(json.dumps(telemetry), flush=True)
            return

        # shortcut: favor fresh telemetry when the surface falls behind.
        if pending.full():
            pending.get_nowait()
        pending.put_nowait((packet, raw, telemetry["rssi"]))

    async def forward_packets(url: str) -> None:
        while True:
            packet, raw, rssi = await pending.get()
            try:
                await asyncio.to_thread(post_packet_to_server, url, raw, rssi, receiver_id)
                print(f"[BLE] node=0x{packet.node_id:08X} seq={packet.seq} -> {url}", flush=True)
            except Exception as exc:
                print(f"[BLE] server post failed: {exc}", flush=True)

    scanner = BleakScanner(detection_callback=_detection_callback)
    await scanner.start()
    task = asyncio.create_task(forward_packets(server_url)) if server_url and not stdout_only else None
    try:
        if duration_s is not None:
            await asyncio.sleep(duration_s)
        else:
            while True:
                await asyncio.sleep(1.0)
    finally:
        try:
            await scanner.stop()
        finally:
            if task is not None:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)


def main() -> None:
    """CLI entrypoint for the StrataGuard BLE advertisement scanner."""
    parser = argparse.ArgumentParser(description="StrataGuard BLE Advertisement Scanner")
    parser.add_argument(
        "--server-url",
        default="http://127.0.0.1:8000",
        help="StrataGuard Surface server base URL",
    )
    parser.add_argument(
        "--stdout-only",
        action="store_true",
        help="Print decoded JSON packets to stdout instead of posting to server",
    )
    parser.add_argument("--receiver-id", help="Map anchor for this scanner: portal, crosscut, or face")
    parser.add_argument(
        "--duration",
        type=float,
        default=None,
        help="Optional scan duration in seconds (runs indefinitely if omitted)",
    )
    args = parser.parse_args()
    asyncio.run(
        scan_loop(
            server_url=args.server_url,
            stdout_only=args.stdout_only,
            duration_s=args.duration,
            receiver_id=args.receiver_id,
        )
    )


if __name__ == "__main__":
    main()
