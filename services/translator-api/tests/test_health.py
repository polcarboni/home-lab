import pytest
from fastapi.testclient import TestClient

from app.main import create_app

KEY = "k" * 32


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(KEY, "de,it", ["true"], "unused"))


def test_right_key_is_ok(client):
    r = client.get("/v1/health", headers={"Authorization": f"Bearer {KEY}"})
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_no_key_is_refused(client):
    assert client.get("/v1/health").status_code == 401


def test_wrong_key_is_refused(client):
    r = client.get("/v1/health", headers={"Authorization": "Bearer " + "x" * 32})
    assert r.status_code == 401


def test_no_docs_pages(client):
    # FastAPI's automatic docs are switched off: they would list every endpoint.
    headers = {"Authorization": f"Bearer {KEY}"}
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path, headers=headers).status_code == 404


def test_short_key_refuses_to_start():
    with pytest.raises(RuntimeError):
        create_app("too-short", "de,it")
