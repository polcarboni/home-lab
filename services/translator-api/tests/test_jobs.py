import pytest
from fastapi.testclient import TestClient

from app.main import create_app

KEY = "k" * 32
AUTH = {"Authorization": f"Bearer {KEY}"}
VIDEO = "dQw4w9WgXcQ"  # any 11-character ID


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(KEY, "de,it", ["true"], "unused"))


def test_new_job_is_queued(client):
    r = client.post("/v1/jobs", json={"video_id": VIDEO, "target": "de", "client": "v1"}, headers=AUTH)
    assert r.status_code == 202
    body = r.json()
    assert body["status"] == "queued"
    # and it can be read back
    r = client.get(f"/v1/jobs/{body['id']}", headers=AUTH)
    assert r.status_code == 200
    assert r.json() == {"id": body["id"], "status": "queued", "position": 1}


def test_ids_are_different(client):
    ids = {
        client.post("/v1/jobs", json={"video_id": VIDEO, "target": "it", "client": "v1"}, headers=AUTH).json()["id"]
        for _ in range(3)
    }
    assert len(ids) == 3


@pytest.mark.parametrize(
    "video_id",
    [
        "short",                                        # too short
        "dQw4w9WgXcQx",                                 # too long
        "dQw4w9WgX;Q",                                  # bad character
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",  # a URL, not an ID
    ],
)
def test_bad_video_id_is_refused(client, video_id):
    r = client.post("/v1/jobs", json={"video_id": video_id, "target": "de", "client": "v1"}, headers=AUTH)
    assert r.status_code == 422


def test_language_not_in_list_is_refused(client):
    r = client.post("/v1/jobs", json={"video_id": VIDEO, "target": "fr", "client": "v1"}, headers=AUTH)
    assert r.status_code == 422


def test_extra_fields_are_refused(client):
    body = {"video_id": VIDEO, "target": "de", "client": "v1", "url": "https://example.com/x"}
    assert client.post("/v1/jobs", json=body, headers=AUTH).status_code == 422


def test_unknown_job_is_404(client):
    assert client.get("/v1/jobs/does-not-exist", headers=AUTH).status_code == 404


def test_jobs_need_the_key(client):
    assert client.post("/v1/jobs", json={"video_id": VIDEO, "target": "de", "client": "v1"}).status_code == 401
    assert client.get("/v1/jobs/anything").status_code == 401


def test_empty_language_list_refuses_to_start():
    with pytest.raises(RuntimeError):
        create_app(KEY, "")


@pytest.mark.parametrize(
    "client_tag",
    [
        None,               # missing
        "",                 # empty
        "a" * 65,           # too long
        "1.2.3.4",          # dots: not an IP or a name
        "visitor 1",        # space
    ],
)
def test_bad_client_tag_is_refused(client, client_tag):
    body = {"video_id": VIDEO, "target": "de"}
    if client_tag is not None:
        body["client"] = client_tag
    assert client.post("/v1/jobs", json=body, headers=AUTH).status_code == 422
