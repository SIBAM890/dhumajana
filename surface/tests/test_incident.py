from pathlib import Path

from fastapi.testclient import TestClient

from strataguard_surface.incident import REFERENCES, build_incident, retrieve
from strataguard_surface.server import create_app


# The Android decoder checks the same firmware-shaped wire fixture.
PACKET = "4753010047530c0000000109d8ff8200920958020000020000007aec"


def test_tunnel_tracks_receivers_and_separates_simulated_positions() -> None:
    with TestClient(create_app()) as client:
        for receiver, rssi in (("portal", -78), ("face", -50)):
            response = client.post("/api/ble/ingest", json={
                "hex": PACKET, "receiver_id": receiver, "rssi": rssi,
            })
            assert response.status_code == 200
        assert client.post("/api/ble/ingest", json={"hex": PACKET, "demo": True}).is_success
        readings = client.get("/api/tunnel").json()["observations"]
        assert [(reading["receiver_id"], reading["rssi"]) for reading in readings] == [
            ("portal", -78), ("face", -50),
        ]
        assert client.post("/api/ble/ingest", json={"hex": PACKET, "rssi": 900}).status_code == 422
        client.post("/api/reset")
        assert client.get("/api/tunnel").json()["observations"] == []


def test_copilot_cites_alert_and_report_excludes_unverified_records() -> None:
    with TestClient(create_app()) as client:
        client.post("/api/demo/seed")
        before = client.get("/api/logs").json()["records"]
        client.post("/api/ble/ingest", json={"hex": PACKET, "rssi": -64})
        incident = client.get("/api/incident").json()
        assert "MQ-4 surge, Motionless SOS" in incident["summary"]
        assert "-64 dBm" in incident["summary"]
        assert len(incident["sources"]) == 3
        assert incident["checklist"]
        assert incident["verified_count"] == 5

        client.post("/api/tamper-simulate", params={"index": 2})
        assert client.get("/api/logs").json()["broken_position"] == 2
        report = client.get("/api/incident/report")
        assert "attachment" in report.headers["content-disposition"]
        assert str(before[1]["timestamp_ms"]) in report.text
        assert str(before[2]["timestamp_ms"]) not in report.text
        assert "Hash mismatch at index 2" in report.text
        assert client.get("/assets/incident.js").is_success


def test_retrieve_returns_empty_on_zero_overlap() -> None:
    assert retrieve(REFERENCES, "nonexistent_keyword_xyz") == []


def test_build_incident_grounds_checklist_in_retrieved_sources() -> None:
    entry = {
        "received_at_ms": 10_000,
        "demo": False,
        "rssi": -60,
        "receiver_id": "face",
        "packet": {
            "node_id": 0x53470001,
            "mode": 1,
            "alert_flags": 0x01,
        },
    }
    incident = build_incident(entry, [], "empty", REFERENCES, now_ms=11_000)
    assert incident["sources"]
    first_title = incident["sources"][0]["title"]
    assert any(first_title in step for step in incident["checklist"])


def test_tunnel_js_prefers_most_recent_observation_and_all_alert_bits() -> None:
    js_path = Path(__file__).resolve().parents[1] / "strataguard_surface" / "static" / "incident.js"
    js_text = js_path.read_text(encoding="utf-8")
    assert "received_at_ms" in js_text
    assert "packet.seq" in js_text
    assert "& 0x0F" in js_text
    assert "handhelds.forEach" not in js_text
