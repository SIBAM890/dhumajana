import time

from fastapi.testclient import TestClient

from strataguard_surface.server import create_app


def reading(node, seq, flags, **extra):
    return dict(node_id=node, seq=seq, mode=1, alert_flags=flags, mq4_delta=520,
                co_trend=40, peak_g_mg=2190, uptime_s=seq, event_count=1, **extra)


def test_history_uses_first_frame_and_survives_restart(tmp_path):
    path = tmp_path / "history.sqlite"
    with TestClient(create_app(path)) as client:
        def ingest(node, seq, flags, **extra):
            response = client.post("/api/ble/ingest", json=reading(node, seq, flags, **extra))
            assert response.status_code == 200

        ingest(1, 1, 5, receiver_id="portal", rssi=-76)
        ingest(1, 1, 5, receiver_id="face", rssi=-51)
        ingest(1, 2, 1, receiver_id="crosscut")
        ingest(2, 1, 8)
        ingest(2, 2, 0)
        ingest(3, 1, 2, demo=True)
        snapshot = client.get("/api/monitor").json()
        assert [item["packet"]["alert_flags"] for item in snapshot["nodes"]] == [1, 0]
        assert len(snapshot["events"]) == 3
        assert {row["receiver_id"] for row in snapshot["events"]} == {"face", None}
        ingest(1, 3, 0)
        ingest(1, 4, 1)

    with TestClient(create_app(path)) as client:
        snapshot = client.get("/api/monitor").json()
        assert len(snapshot["events"]) == 4
        assert snapshot["nodes"] == []
        assert {row["kind"] for row in snapshot["events"]} == {"mq4", "shock", "sos"}


def test_operator_report_is_validated_and_kept_separate(tmp_path):
    path = tmp_path / "reports.sqlite"
    report = dict(kind="collapse", receiver_id="face", location="Support 12",
                  reporter="Operations", notes="Radio report", occurred_at_ms=int(time.time()*1000)-5000)
    with TestClient(create_app(path)) as client:
        for invalid in [dict(kind="shock"), dict(receiver_id="unknown"), dict(location="   "),
                        dict(occurred_at_ms=report["occurred_at_ms"] + 60000)]:
            assert client.post("/api/monitor/reports", json=report | invalid).status_code == 422
        assert client.post("/api/monitor/reports", json=report).status_code == 201
        client.post("/api/reset")
        events = client.get("/api/monitor").json()["events"]
        assert len(events) == 1
        assert events[0]["source"] == "Operator"
        assert events[0]["location"] == report["location"]
        assert client.get("/api/logs").json()["count"] == 0

