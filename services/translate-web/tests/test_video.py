"""GET /translate/api/video: title and channel, with a fake YouTube (no network)."""

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.youtube import VideoInfo
from fakes import FakeJetson

ID = "jNQXAC9IVRw"


def fake_youtube(calls: list):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        asked = request.url.params["url"]
        if asked.endswith(ID):
            return httpx.Response(200, json={"title": "Me at the zoo", "author_name": "jawed", "html": "<iframe…>"})
        if asked.endswith("slowslowslo"):
            raise httpx.ConnectTimeout("too slow")
        return httpx.Response(404, text="Not Found")
    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.fixture
def setup(tmp_path):
    calls = []
    app = create_app("de", results_dir=tmp_path, jetson=FakeJetson().jetson(),
                     video_info=VideoInfo(fake_youtube(calls)))
    return TestClient(app, base_url="https://testserver"), calls


def test_title_and_channel_only(setup):
    client, _ = setup
    r = client.get("/translate/api/video", params={"url": f"https://youtu.be/{ID}"})
    assert r.status_code == 200
    assert r.json() == {"video_id": ID, "title": "Me at the zoo", "channel": "jawed"}  # no html passed on


def test_asks_youtube_with_a_built_address(setup):
    client, calls = setup
    client.get("/translate/api/video", params={"url": f"https://m.youtube.com/watch?v={ID}&x=../../"})
    assert calls == [
        f"https://www.youtube.com/oembed?url=https%3A%2F%2Fwww.youtube.com%2Fwatch%3Fv%3D{ID}&format=json"
    ]


def test_cached(setup):
    client, calls = setup
    for _ in range(3):
        client.get("/translate/api/video", params={"url": ID})
    assert len(calls) == 1


def test_unknown_video(setup):
    client, _ = setup
    r = client.get("/translate/api/video", params={"url": "aaaaaaaaaaa"})
    assert r.status_code == 404 and r.json() == {"detail": "video_not_found"}


def test_youtube_unreachable(setup):
    client, _ = setup
    r = client.get("/translate/api/video", params={"url": "slowslowslo"})
    assert r.status_code == 503 and r.json() == {"detail": "youtube_unavailable"}


def test_bad_link_never_reaches_youtube(setup):
    client, calls = setup
    r = client.get("/translate/api/video", params={"url": "https://evil.com/x"})
    assert r.status_code == 400 and calls == []
