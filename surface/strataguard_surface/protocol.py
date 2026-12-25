"""Binary BLE SurvivalPacket codec, CRC-16/CCITT-FALSE, and SHA-256 blackbox verifier."""

from __future__ import annotations

import hashlib
import struct
from enum import IntEnum, IntFlag
from typing import Any, Sequence

from pydantic import BaseModel, Field

MAGIC: int = 0x5347
STRUCT_FORMAT: str = "<HIIBBhHHIHHH"
BODY_FORMAT: str = "<HIIBBhHHIHH"
PACKET_SIZE: int = struct.calcsize(STRUCT_FORMAT)
assert PACKET_SIZE == 28, f"Expected 28-byte packet, got {PACKET_SIZE}"

GENESIS_HASH: str = "0" * 64


class Mode(IntEnum):
    """Operating mode reported by a StrataGuard node."""

    STATIC = 0
    HANDHELD = 1


class AlertFlag(IntFlag):
    """Bitmask flags for node alert conditions."""

    NONE = 0
    GAS_ALERT = 1 << 0
    CO_ALERT = 1 << 1
    IMPACT_ALERT = 1 << 2
    MOTIONLESS_SOS = 1 << 3
    MQ4_SURGE = GAS_ALERT
    CO_WOBBLE = CO_ALERT
    SHOCK = IMPACT_ALERT


class PacketError(ValueError):
    """Base error raised when decoding or validating a SurvivalPacket."""


class InvalidLengthError(PacketError):
    """Raised when a packet buffer is not exactly 28 bytes."""


class InvalidMagicError(PacketError):
    """Raised when a packet does not start with the 0x5347 magic header."""


class InvalidCRCError(PacketError):
    """Raised when a packet fails CRC-16/CCITT-FALSE verification."""


def crc16_ccitt_false(data: bytes) -> int:
    """Compute CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF) over *data*."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def mode_to_str(mode: int) -> str:
    """Convert numeric mode byte to a human-readable label."""
    if mode == Mode.STATIC:
        return "STATIC"
    if mode == Mode.HANDHELD:
        return "HANDHELD"
    return f"UNKNOWN({mode})"


def decode_alert_flags(flags: int) -> list[str]:
    """Return active alert flag names from a bitmask byte."""
    names: list[str] = []
    for flag in AlertFlag:
        if flag != AlertFlag.NONE and (flags & flag):
            names.append(flag.name or str(flag.value))
    return names


class SurvivalPacket(BaseModel):
    """28-byte little-endian BLE SurvivalPacket."""

    magic: int = Field(default=MAGIC, ge=0, le=0xFFFF)
    node_id: int = Field(..., ge=0, le=0xFFFFFFFF)
    seq: int = Field(..., ge=0, le=0xFFFFFFFF)
    mode: int = Field(default=Mode.STATIC, ge=0, le=0xFF)
    alert_flags: int = Field(default=0, ge=0, le=0xFF)
    mq4_delta: int = Field(..., ge=-32768, le=32767)
    co_trend: int = Field(..., ge=0, le=0xFFFF)
    peak_g_mg: int = Field(..., ge=0, le=0xFFFF)
    uptime_s: int = Field(..., ge=0, le=0xFFFFFFFF)
    event_count: int = Field(..., ge=0, le=0xFFFF)
    reserved: int = Field(default=0, ge=0, le=0xFFFF)
    crc16: int | None = Field(default=None, ge=0, le=0xFFFF)

    def to_bytes(self) -> bytes:
        """Encode this packet into its 28-byte little-endian wire representation."""
        return encode_packet(self)

    @classmethod
    def from_bytes(cls, data: bytes) -> SurvivalPacket:
        """Decode and validate a 28-byte wire buffer into a SurvivalPacket."""
        return decode_packet(data)

    def to_telemetry_dict(self) -> dict[str, Any]:
        """Return packet fields enriched with human-readable mode and alert names."""
        data = self.model_dump()
        data["mode_name"] = mode_to_str(self.mode)
        data["alerts"] = decode_alert_flags(self.alert_flags)
        return data


def encode_packet(packet: SurvivalPacket) -> bytes:
    """Pack a SurvivalPacket into 28 little-endian bytes with CRC-16/CCITT-FALSE."""
    body = struct.pack(
        BODY_FORMAT,
        packet.magic,
        packet.node_id,
        packet.seq,
        packet.mode,
        packet.alert_flags,
        packet.mq4_delta,
        packet.co_trend,
        packet.peak_g_mg,
        packet.uptime_s,
        packet.event_count,
        packet.reserved,
    )
    crc = crc16_ccitt_false(body)
    return body + struct.pack("<H", crc)


def decode_packet(data: bytes) -> SurvivalPacket:
    """Decode and validate a 28-byte little-endian SurvivalPacket."""
    if len(data) != PACKET_SIZE:
        raise InvalidLengthError(
            f"Invalid packet length: expected {PACKET_SIZE} bytes, got {len(data)}"
        )

    (
        magic,
        node_id,
        seq,
        mode,
        alert_flags,
        mq4_delta,
        co_trend,
        peak_g_mg,
        uptime_s,
        event_count,
        reserved,
        crc16,
    ) = struct.unpack(STRUCT_FORMAT, data)

    if magic != MAGIC:
        raise InvalidMagicError(
            f"Invalid magic header: expected 0x{MAGIC:04X}, got 0x{magic:04X}"
        )

    expected_crc = crc16_ccitt_false(data[:26])
    if crc16 != expected_crc:
        raise InvalidCRCError(
            f"CRC mismatch: expected 0x{expected_crc:04X}, got 0x{crc16:04X}"
        )

    return SurvivalPacket(
        magic=magic,
        node_id=node_id,
        seq=seq,
        mode=mode,
        alert_flags=alert_flags,
        mq4_delta=mq4_delta,
        co_trend=co_trend,
        peak_g_mg=peak_g_mg,
        uptime_s=uptime_s,
        event_count=event_count,
        reserved=reserved,
        crc16=crc16,
    )


class BlackboxRecord(BaseModel):
    """Single SHA-256 hash-chained blackbox log entry."""

    index: int = Field(..., ge=0)
    timestamp_ms: int = Field(..., ge=0)
    event_type: str
    peak_g_mg: int = Field(..., ge=0)
    mode: str | int
    prev_hash: str
    hash: str
    node_id: int | None = Field(default=None, ge=0)


def canonical_record_string(
    index: int,
    timestamp_ms: int,
    event_type: str,
    peak_g_mg: int,
    mode: str | int,
    prev_hash: str,
    node_id: int | None = None,
) -> str:
    """Build the canonical string hashed by the StrataGuard blackbox chain."""
    if node_id is not None:
        return f"{index}|{timestamp_ms}|{event_type}|{peak_g_mg}|{mode}|{node_id}|{prev_hash}"
    return f"{index}|{timestamp_ms}|{event_type}|{peak_g_mg}|{mode}|{prev_hash}"


def compute_record_hash(
    index: int,
    timestamp_ms: int,
    event_type: str,
    peak_g_mg: int,
    mode: str | int,
    prev_hash: str,
    node_id: int | None = None,
) -> str:
    """Compute lowercase SHA-256 hex digest for a blackbox record."""
    canonical = canonical_record_string(
        index=index,
        timestamp_ms=timestamp_ms,
        event_type=event_type,
        peak_g_mg=peak_g_mg,
        mode=mode,
        prev_hash=prev_hash,
        node_id=node_id,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def verify_chain(
    records: Sequence[BlackboxRecord | dict[str, Any]],
) -> tuple[bool, int | None, str]:
    """Verify a sequence of SHA-256 hash-chained blackbox records.

    Returns (is_valid, broken_index, reason).
    """
    valid, index, _, reason = inspect_chain(records)
    return valid, index, reason


def inspect_chain(
    records: Sequence[BlackboxRecord | dict[str, Any]],
) -> tuple[bool, int | None, int | None, str]:
    """Include the failing row position for callers that render the original list."""
    if not records:
        return True, None, None, "Empty chain"

    expected_prev_hash = GENESIS_HASH
    for expected_index, raw_record in enumerate(records):
        rec = (
            raw_record
            if isinstance(raw_record, BlackboxRecord)
            else BlackboxRecord.model_validate(raw_record)
        )

        if rec.index != expected_index:
            return (
                False,
                rec.index,
                expected_index,
                f"Index mismatch: expected {expected_index}, got {rec.index}",
            )

        if rec.prev_hash != expected_prev_hash:
            return (
                False,
                rec.index,
                expected_index,
                f"Broken prev_hash link at index {rec.index}",
            )

        expected_hash = compute_record_hash(
            index=rec.index,
            timestamp_ms=rec.timestamp_ms,
            event_type=rec.event_type,
            peak_g_mg=rec.peak_g_mg,
            mode=rec.mode,
            prev_hash=rec.prev_hash,
            node_id=rec.node_id,
        )
        if rec.hash != expected_hash:
            return (
                False,
                rec.index,
                expected_index,
                f"Hash mismatch at index {rec.index} (record tampered)",
            )

        expected_prev_hash = rec.hash

    return True, None, None, f"Chain verified ({len(records)} records)"
