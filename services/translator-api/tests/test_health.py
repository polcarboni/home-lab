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
    assert r.json() == {"status": "ok", "translator": {"version": None, "revision": None}}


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


# --- The translator release, shown by /v1/health ---

COMMIT = "cc8828b7590840590d45979a5d976bda2cded6f8"
AUTH = {"Authorization": f"Bearer {KEY}"}


def health_of(**settings) -> dict:
    app = create_app(KEY, "de,it", ["true"], "unused", **settings)
    return TestClient(app).get("/v1/health", headers=AUTH).json()["translator"]


def test_release_is_shown():
    assert health_of(translator_version="v0.1.0", translator_revision=COMMIT) == {
        "version": "v0.1.0", "revision": COMMIT,
    }


def test_release_from_the_environment(monkeypatch):
    monkeypatch.setenv("TRANSLATOR_VERSION", "v1.12.3")
    monkeypatch.setenv("TRANSLATOR_REVISION", COMMIT)
    assert health_of() == {"version": "v1.12.3", "revision": COMMIT}


@pytest.mark.parametrize("version", ["", "0.1.0", "v0.1", "v0.1.0-rc1", "latest", "v0.1.0\n", "<b>v1</b>"])
def test_odd_version_is_not_shown(version):
    assert health_of(translator_version=version, translator_revision=COMMIT)["version"] is None


@pytest.mark.parametrize("revision", ["", COMMIT[:7], COMMIT.upper(), COMMIT + "0", "x" * 40])
def test_odd_revision_is_not_shown(revision):
    assert health_of(translator_version="v0.1.0", translator_revision=revision)["revision"] is None


def test_release_needs_the_key():
    app = create_app(KEY, "de,it", ["true"], "unused", translator_version="v0.1.0")
    assert TestClient(app).get("/v1/health").status_code == 401
