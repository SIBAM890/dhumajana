"""Unit tests for StrataGuard binary protocol, CRC-16, and SHA-256 chain."""

import struct

import pytest

from strataguard_surface.protocol import (
    GENESIS_HASH,
    MAGIC,
    PACKET_SIZE,
    STRUCT_FORMAT,
    AlertFlag,
    BlackboxRecord,
    InvalidCRCError,
    InvalidLengthError,
    InvalidMagicError,
    Mode,
    SurvivalPacket,
    compute_record_hash,
    crc16_ccitt_false,
    decode_packet,
    encode_packet,
    verify_chain,
)


def _make_chain(count: int = 4) -> list[BlackboxRecord]:
    records: list[BlackboxRecord] = []
    prev_hash = GENESIS_HASH
    for idx in range(count):
        ts = 1_700_000_000_000 + idx * 1000
        event_type = "IMPACT" if idx == count - 1 else "HEARTBEAT"
        peak_g_mg = 1000 + idx * 250
        mode = "HANDHELD" if idx % 2 else "STATIC"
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


def test_struct_size_is_28_bytes() -> None:
    assert struct.calcsize(STRUCT_FORMAT) == 28
    assert PACKET_SIZE == 28


def test_crc16_ccitt_false_standard_vector() -> None:
    # Standard CRC-16/CCITT-FALSE check value for ASCII "123456789" is 0x29B1
    assert crc16_ccitt_false(b"123456789") == 0x29B1


def test_survival_packet_encode_decode_roundtrip() -> None:
    pkt = SurvivalPacket(
        node_id=0xCAFEBABE,
        seq=42,
        mode=Mode.HANDHELD,
        alert_flags=int(AlertFlag.GAS_ALERT | AlertFlag.IMPACT_ALERT),
        mq4_delta=-320,
        co_trend=512,
        peak_g_mg=2750,
        uptime_s=86400,
        event_count=7,
        reserved=0x00A5,
    )
    raw = encode_packet(pkt)
    assert len(raw) == 28
    assert raw[:2] == b"\x47\x53"  # 0x5347 little-endian

    decoded = decode_packet(raw)
    assert decoded.magic == MAGIC
    assert decoded.node_id == 0xCAFEBABE
    assert decoded.seq == 42
    assert decoded.mode == Mode.HANDHELD
    assert decoded.alert_flags == (AlertFlag.GAS_ALERT | AlertFlag.IMPACT_ALERT)
    assert decoded.mq4_delta == -320
    assert decoded.co_trend == 512
    assert decoded.peak_g_mg == 2750
    assert decoded.uptime_s == 86400
    assert decoded.event_count == 7
    assert decoded.reserved == 0x00A5
    assert decoded.crc16 == crc16_ccitt_false(raw[:26])

    telemetry = decoded.to_telemetry_dict()
    assert telemetry["mode_name"] == "HANDHELD"
    assert telemetry["alerts"] == ["GAS_ALERT", "IMPACT_ALERT"]


def test_decode_rejects_bad_length() -> None:
    with pytest.raises(InvalidLengthError):
        decode_packet(b"\x47\x53" + b"\x00" * 10)
    with pytest.raises(InvalidLengthError):
        decode_packet(b"\x00" * 29)


def test_decode_rejects_bad_magic() -> None:
    pkt = SurvivalPacket(
        node_id=1,
        seq=1,
        mode=Mode.STATIC,
        alert_flags=0,
        mq4_delta=0,
        co_trend=10,
        peak_g_mg=1000,
        uptime_s=5,
        event_count=0,
    )
    raw = bytearray(encode_packet(pkt))
    raw[0] = 0x00
    raw[1] = 0x00
    # Recompute CRC so magic check is specifically isolated
    crc = crc16_ccitt_false(bytes(raw[:26]))
    raw[26:28] = struct.pack("<H", crc)

    with pytest.raises(InvalidMagicError):
        decode_packet(bytes(raw))


def test_decode_rejects_bad_crc() -> None:
    pkt = SurvivalPacket(
        node_id=100,
        seq=9,
        mode=Mode.STATIC,
        alert_flags=0,
        mq4_delta=15,
        co_trend=25,
        peak_g_mg=1020,
        uptime_s=120,
        event_count=1,
    )
    raw = bytearray(encode_packet(pkt))
    raw[12] ^= 0x01  # corrupt mq4_delta byte
    with pytest.raises(InvalidCRCError):
        decode_packet(bytes(raw))


def test_verify_chain_empty_and_valid() -> None:
    ok, broken, _ = verify_chain([])
    assert ok is True
    assert broken is None

    chain = _make_chain(5)
    ok, broken, reason = verify_chain(chain)
    assert ok is True
    assert broken is None
    assert "5 records" in reason


def test_verify_chain_detects_tampered_record() -> None:
    chain = _make_chain(4)
    chain[2].peak_g_mg += 999  # mutate without updating hash
    ok, broken, reason = verify_chain(chain)
    assert ok is False
    assert broken == 2
    assert "tampered" in reason.lower() or "mismatch" in reason.lower()


def test_verify_chain_detects_broken_prev_hash_link() -> None:
    chain = _make_chain(4)
    chain[3].prev_hash = "f" * 64
    ok, broken, reason = verify_chain(chain)
    assert ok is False
    assert broken == 3
    assert "prev_hash" in reason


def test_verify_chain_detects_index_mismatch() -> None:
    chain = _make_chain(3)
    chain[1].index = 5
    ok, broken, reason = verify_chain(chain)
    assert ok is False
    assert broken == 5
    assert "index" in reason.lower()


def test_alert_flag_aliases_and_no_tamper_alert() -> None:
    assert AlertFlag.MQ4_SURGE == 1
    assert AlertFlag.CO_WOBBLE == 2
    assert AlertFlag.SHOCK == 4
    assert AlertFlag.MOTIONLESS_SOS == 8
    assert not hasattr(AlertFlag, "TAMPER_ALERT")


def test_verify_chain_with_integer_mode_and_node_id() -> None:
    node_id = 0x53470001
    records: list[BlackboxRecord] = []
    prev_hash = GENESIS_HASH
    for idx in range(3):
        ts = 1000 + idx * 500
        mode = idx % 2
        digest = compute_record_hash(
            index=idx,
            timestamp_ms=ts,
            event_type="TELEMETRY",
            peak_g_mg=1000 + idx * 100,
            mode=mode,
            prev_hash=prev_hash,
            node_id=node_id,
        )
        records.append(
            BlackboxRecord(
                index=idx,
                timestamp_ms=ts,
                event_type="TELEMETRY",
                peak_g_mg=1000 + idx * 100,
                mode=mode,
                node_id=node_id,
                prev_hash=prev_hash,
                hash=digest,
            )
        )
        prev_hash = digest

    ok, broken, reason = verify_chain(records)
    assert ok is True
    assert broken is None
    assert "3 records" in reason

    records[1].node_id = node_id + 1
    ok, broken, _ = verify_chain(records)
    assert ok is False
    assert broken == 1
