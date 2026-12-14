"""GET /translate/api/status: Jetson online? Which translator release?"""

import httpx
import pytest
from fastapi.testclient import TestClient

import app.main
from app.jetson import Jetson
from app.main import create_app
from fakes import KEY, FakeJetson, fake_youtube

COMMIT = "cc8828b7590840590d45979a5d976bda2cded6f8"
STATUS = "/translate/api/status"
NO_RELEASE = {"version": None, "commit": None}


def client_for(tmp_path, jetson: Jetson) -> TestClient:
    return TestClient(create_app("de,it", results_dir=tmp_path, jetson=jetson, video_info=fake_youtube()))


def answering(response: httpx.Response) -> Jetson:
    client = httpx.Client(transport=httpx.MockTransport(lambda request: response))
    return Jetson("http://jetson:8000", KEY, client=client)


def test_online_with_release(tmp_path):
    fake = FakeJetson(translator={"version": "v0.1.0", "revision": COMMIT})
    r = client_for(tmp_path, fake.jetson()).get(STATUS)
    assert r.status_code == 200
    assert r.json() == {"online": True, "version": "v0.1.0", "commit": "cc8828b"}


def test_offline_has_no_release(tmp_path):
    fake = FakeJetson(down=True, translator={"version": "v0.1.0", "revision": COMMIT})
    assert client_for(tmp_path, fake.jetson()).get(STATUS).json() == {"online": False, **NO_RELEASE}


def test_wrong_key_is_offline(tmp_path):
    jetson = answering(httpx.Response(401, json={"detail": "not allowed"}))
    assert client_for(tmp_path, jetson).get(STATUS).json() == {"online": False, **NO_RELEASE}


@pytest.mark.parametrize("response", [
    httpx.Response(200, json={"status": "ok"}),                        # older API
    httpx.Response(200, json={"status": "ok", "translator": None}),    # no labels
    httpx.Response(200, json={"translator": {"version": "<script>", "revision": "zz"}}),
    httpx.Response(200, json={"translator": {"version": "latest", "revision": COMMIT[:7]}}),
    httpx.Response(200, json={"translator": {"version": 1, "revision": None}}),
    httpx.Response(200, json={"translator": "v0.1.0"}),
    httpx.Response(200, json=["v0.1.0"]),
    httpx.Response(200, text="ok"),                                    # not JSON
])
def test_odd_answer_is_online_without_release(tmp_path, response):
    assert client_for(tmp_path, answering(response)).get(STATUS).json() == {"online": True, **NO_RELEASE}


def test_answer_is_reused_for_a_while(tmp_path):
    fake = FakeJetson(translator={"version": "v0.1.0", "revision": COMMIT})
    client = client_for(tmp_path, fake.jetson())
    for _ in range(5):
        assert client.get(STATUS).json()["version"] == "v0.1.0"
    assert fake.calls.count(("GET", "/v1/health")) == 1


def test_new_release_shows_after_the_keep_time(tmp_path, monkeypatch):
    monkeypatch.setattr(app.main, "STATUS_KEEP", 0.0)
    fake = FakeJetson(translator={"version": "v0.1.0", "revision": COMMIT})
    client = client_for(tmp_path, fake.jetson())
    assert client.get(STATUS).json()["version"] == "v0.1.0"
    fake.translator = {"version": "v0.2.0", "revision": "a" * 40}
    assert client.get(STATUS).json() == {"online": True, "version": "v0.2.0", "commit": "aaaaaaa"}
    fake.down = True
    assert client.get(STATUS).json() == {"online": False, **NO_RELEASE}
