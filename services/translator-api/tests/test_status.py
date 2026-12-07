"""GET /v1/status and the position of a waiting job."""

from fastapi.testclient import TestClient
from helpers import AUTH, FAKE, KEY, VIDEO, cancel, job, submit, wait_until_running

from app.main import create_app


def status(client) -> dict:
    return client.get("/v1/status", headers=AUTH).json()


def test_idle(tmp_path):
    with TestClient(create_app(KEY, "de,it", FAKE, tmp_path, max_waiting=4)) as c:
        assert status(c) == {"running": None, "waiting": [], "max_waiting": 4}


def test_running_and_waiting_in_order(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("FAKE_MODE", "hang")
    with TestClient(create_app(KEY, "de,it", FAKE, tmp_path, timeout=600)) as c:
        a = submit(c, "anna")
        wait_until_running(c, a)
        b = submit(c, "bruno")
        d = submit(c, "dora")
        s = status(c)
        assert s["running"]["id"] == a
        assert s["running"]["client"] == "anna"
        assert s["running"]["video_id"] == VIDEO
        assert 0 <= s["running"]["seconds"] <= 5
        assert 595 <= s["running"]["timeout_in"] <= 600
        assert s["waiting"] == [
            {"position": 1, "id": b, "client": "bruno"},
            {"position": 2, "id": d, "client": "dora"},
        ]
        assert job(c, b)["position"] == 1
        assert job(c, d)["position"] == 2
        assert "position" not in job(c, a)  # running: no position

        cancel(c, b)  # bruno leaves the line: dora moves up
        assert job(c, d)["position"] == 1
        assert [w["client"] for w in status(c)["waiting"]] == ["dora"]


def test_status_needs_the_key(tmp_path):
    with TestClient(create_app(KEY, "de,it", FAKE, tmp_path)) as c:
        assert c.get("/v1/status").status_code == 401
