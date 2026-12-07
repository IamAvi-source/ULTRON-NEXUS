import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend import server
from backend.server import ORCH, app


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(server.WAKE, "start", lambda: (False, "disabled in tests"))
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        yield c


def test_index_and_status(client):
    assert client.get("/").status_code == 200
    assert client.get("/api/status").json()["tools"] >= 40


def test_rejects_foreign_host_and_origin(client):
    assert client.get("/api/settings", headers={"Host": "evil.example"}).status_code == 403
    assert client.post("/api/clear", headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.post("/api/clear", headers={"Origin": "http://127.0.0.1:8765"}).status_code == 200


def test_settings_never_leak_keys(client):
    data = client.get("/api/settings").json()
    assert all(v in ("", "********") for v in data["api_keys"].values())


LOCAL = {"Host": "127.0.0.1:8765", "Origin": "http://localhost:8765"}


def test_websocket_stop_when_idle(client):
    with client.websocket_connect("/ws", headers=LOCAL) as ws:
        seen = {ws.receive_json()["type"] for _ in range(3)}
        assert {"telemetry", "wake", "status"} <= seen
        ws.send_text("not json")
        ws.send_json({"type": "stop"})
        assert ws.receive_json()["type"] == "reply"
    assert not ORCH.busy


def test_websocket_rejects_foreign_origin(client):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws", headers={**LOCAL, "Origin": "https://evil.example"}):
            pass
