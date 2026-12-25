"""Unit tests for StrataGuard Surface FastAPI server and BLE extraction."""

import base64

import pytest
from fastapi.testclient import TestClient

from strataguard_surface.ble_scanner import extract_survival_packet
from strataguard_surface.protocol import (
    GENESIS_HASH,
    MAGIC,
    Mode,
    SurvivalPacket,
    compute_record_hash,
    encode_packet,
)
from strataguard_surface.server import create_app


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


def _sample_records(count: int = 3) -> list[dict]:
    records: list[dict] = []
    prev_hash = GENESIS_HASH
    for idx in range(count):
        ts = 1_700_000_000_000 + idx * 1000
        event_type = "BOOT" if idx == 0 else "TELEMETRY"
        peak_g_mg = 1000 + idx * 100
        mode = "STATIC"
        digest = compute_record_hash(idx, ts, event_type, peak_g_mg, mode, prev_hash)
        records.append(
            {
                "index": idx,
                "timestamp_ms": ts,
                "event_type": event_type,
                "peak_g_mg": peak_g_mg,
                "mode": mode,
                "prev_hash": prev_hash,
                "hash": digest,
            }
        )
        prev_hash = digest
    return records


def _sample_packet_bytes() -> bytes:
    pkt = SurvivalPacket(
        node_id=0x53470001,
        seq=12,
        mode=Mode.STATIC,
        alert_flags=0x03,
        mq4_delta=140,
        co_trend=220,
        peak_g_mg=1050,
        uptime_s=600,
        event_count=2,
        reserved=0,
    )
    return encode_packet(pkt)


def test_index_serves_html_without_emojis(client: TestClient) -> None:
    resp = client.get("/")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    assert "StrataGuard Surface" in resp.text
    # Ensure no non-ASCII emoji characters in dashboard HTML
    assert all(ord(ch) < 0x1F000 for ch in resp.text)


def test_health_endpoint(client: TestClient) -> None:
    resp = client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["service"] == "strataguard-surface"
    assert data["record_count"] == 0
    assert data["ble_packets_received"] == 0


def test_sync_logs_and_tamper_simulate(client: TestClient) -> None:
    records = _sample_records(4)
    sync_resp = client.post("/api/sync", json=records)
    assert sync_resp.status_code == 200
    sync_data = sync_resp.json()
    assert sync_data["count"] == 4
    assert sync_data["is_valid"] is True
    assert sync_data["broken_index"] is None

    logs_resp = client.get("/api/logs")
    assert logs_resp.status_code == 200
    logs_data = logs_resp.json()
    assert logs_data["count"] == 4
    assert logs_data["is_valid"] is True
    assert len(logs_data["records"]) == 4

    tamper_resp = client.post("/api/tamper-simulate", json={"index": 1})
    assert tamper_resp.status_code == 200
    tamper_data = tamper_resp.json()
    assert tamper_data["tampered_index"] == 1
    assert tamper_data["is_valid"] is False
    assert tamper_data["broken_index"] == 1

    logs_after = client.get("/api/logs").json()
    assert logs_after["is_valid"] is False
    assert logs_after["broken_index"] == 1


def test_tamper_simulate_empty_returns_400(client: TestClient) -> None:
    resp = client.post("/api/tamper-simulate")
    assert resp.status_code == 400


def test_demo_seed_and_reset(client: TestClient) -> None:
    seed_resp = client.post("/api/demo/seed")
    assert seed_resp.status_code == 200
    assert seed_resp.json()["count"] == 5
    assert seed_resp.json()["is_valid"] is True

    reset_resp = client.post("/api/reset")
    assert reset_resp.status_code == 200
    assert client.get("/api/logs").json()["count"] == 0


def test_ble_ingest_hex_base64_and_decoded(client: TestClient) -> None:
    assert client.get("/api/ble/latest").json()["packet"] is None

    raw = _sample_packet_bytes()

    # 1. Hex ingest
    hex_resp = client.post("/api/ble/ingest", json={"hex": raw.hex()})
    assert hex_resp.status_code == 200
    assert hex_resp.json()["packet"]["node_id"] == 0x53470001
    assert hex_resp.json()["packet"]["mode_name"] == "STATIC"

    # 2. Base64 ingest
    b64_resp = client.post(
        "/api/ble/ingest",
        json={"base64": base64.b64encode(raw).decode("ascii")},
    )
    assert b64_resp.status_code == 200
    assert b64_resp.json()["packet"]["seq"] == 12

    # 3. Decoded JSON ingest
    decoded_resp = client.post(
        "/api/ble/ingest",
        json={
            "node_id": 0x53470002,
            "seq": 99,
            "mode": 1,
            "alert_flags": 4,
            "mq4_delta": -10,
            "co_trend": 55,
            "peak_g_mg": 3100,
            "uptime_s": 900,
            "event_count": 3,
        },
    )
    assert decoded_resp.status_code == 200
    assert decoded_resp.json()["packet"]["mode_name"] == "HANDHELD"
    assert decoded_resp.json()["packet"]["alerts"] == ["IMPACT_ALERT"]

    latest = client.get("/api/ble/latest").json()
    assert latest["status"] == "ok"
    assert latest["packet"]["node_id"] == 0x53470002
    assert client.get("/api/health").json()["ble_packets_received"] == 3


def test_ble_ingest_rejects_bad_crc_and_bad_hex(client: TestClient) -> None:
    raw = bytearray(_sample_packet_bytes())
    raw[27] ^= 0xFF
    bad_crc_resp = client.post("/api/ble/ingest", json={"hex": bytes(raw).hex()})
    assert bad_crc_resp.status_code == 400

    bad_hex_resp = client.post("/api/ble/ingest", json={"hex": "zzzz"})
    assert bad_hex_resp.status_code == 400


def test_ble_scanner_extract_survival_packet() -> None:
    raw = _sample_packet_bytes()
    # Full 28-byte payload in manufacturer_data
    res = extract_survival_packet(manufacturer_data={MAGIC: raw})
    assert res is not None
    pkt, extracted_raw = res
    assert pkt.node_id == 0x53470001
    assert extracted_raw == raw

    # 26-byte payload under company_id == MAGIC (0x5347)
    res2 = extract_survival_packet(manufacturer_data={MAGIC: raw[2:]})
    assert res2 is not None
    assert res2[0].seq == 12


def test_ble_ingest_rejects_invalid_magic_in_json_and_null_strings(client: TestClient) -> None:
    bad_magic = client.post(
        "/api/ble/ingest",
        json={
            "magic": 0x1234,
            "node_id": 0x53470001,
            "seq": 1,
            "mode": 0,
            "alert_flags": 0,
            "mq4_delta": 0,
            "co_trend": 0,
            "peak_g_mg": 1000,
            "uptime_s": 10,
            "event_count": 0,
        },
    )
    assert bad_magic.status_code == 400

    assert client.post("/api/ble/ingest", json={"hex": None}).status_code == 400
    assert client.post("/api/ble/ingest", json={"base64": None}).status_code == 400


def test_alert_resolves_on_healthy_packet_and_keeps_history(client: TestClient) -> None:
    alert_payload = {
        "node_id": 0x53470001,
        "seq": 10,
        "mode": 1,
        "alert_flags": 0x01,
        "mq4_delta": 200,
        "co_trend": 30,
        "peak_g_mg": 1050,
        "uptime_s": 100,
        "event_count": 1,
    }
    assert client.post("/api/ble/ingest", json=alert_payload).status_code == 200
    incident_during_alert = client.get("/api/incident").json()
    assert "MQ-4 surge" in incident_during_alert["summary"]
    assert len(client.app.state.surface.alert_history) == 1

    healthy_payload = {**alert_payload, "seq": 11, "alert_flags": 0, "mq4_delta": 0}
    assert client.post("/api/ble/ingest", json=healthy_payload).status_code == 200
    incident_after = client.get("/api/incident").json()
    assert "no active alert flags" in incident_after["summary"]
    assert client.app.state.surface.latest_alert is None
    assert len(client.app.state.surface.alert_history) == 1
