"""The page's API over HTTP, with real cookies. Each TestClient is one browser."""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from fakes import FakeJetson, fake_youtube

LINK = "https://www.youtube.com/watch?v=jNQXAC9IVRw"


@pytest.fixture
def app(tmp_path):
    # No `with TestClient`: the worker doesn't start, jobs stay where the test puts them.
    return create_app("de,it", max_waiting=2, results_dir=tmp_path,
                      jetson=FakeJetson().jetson(), video_info=fake_youtube())


def browser(app) -> TestClient:
    # https: the visitor cookie is Secure, so it is only sent over https
    return TestClient(app, base_url="https://testserver")


def add(client, url=LINK, target="de"):
    return client.post("/translate/api/jobs", json={"url": url, "target": target})


def test_add_sets_visitor_cookie_and_queues(app):
    anna = browser(app)
    r = add(anna)
    assert r.status_code == 202
    assert r.json()["status"] == "queued" and r.json()["position"] == 1
    cookie = r.headers["set-cookie"]
    for part in ("translate_visitor=", "HttpOnly", "SameSite=strict", "Secure", "Path=/translate/"):
        assert part.lower() in cookie.lower()


def test_status_and_cancel_own_job(app):
    anna = browser(app)
    job_id = add(anna).json()["id"]
    assert anna.get(f"/translate/api/jobs/{job_id}").json()["status"] == "queued"
    r = anna.delete(f"/translate/api/jobs/{job_id}")
    assert r.json() == {"id": job_id, "status": "cancelled"}


def test_other_browser_cannot_see_or_cancel(app):
    anna, bruno = browser(app), browser(app)
    job_id = add(anna).json()["id"]
    assert bruno.get(f"/translate/api/jobs/{job_id}").status_code == 404
    assert bruno.delete(f"/translate/api/jobs/{job_id}").status_code == 404
    assert anna.get(f"/translate/api/jobs/{job_id}").json()["status"] == "queued"


def test_no_cookie_sees_nothing(app):
    job_id = add(browser(app)).json()["id"]
    stranger = TestClient(app, base_url="https://testserver")
    assert stranger.get(f"/translate/api/jobs/{job_id}").status_code == 404


def test_same_browser_replaces_its_waiting_job(app):
    anna = browser(app)
    first = add(anna).json()["id"]
    second = add(anna, target="it").json()["id"]
    assert anna.get(f"/translate/api/jobs/{first}").json()["status"] == "cancelled"
    assert anna.get(f"/translate/api/jobs/{second}").json()["position"] == 1


def test_running_job_blocks_same_browser(app):
    anna = browser(app)
    add(anna)
    app.state.line.take_next(0)  # the worker (step 2) picks it up
    r = add(anna)
    assert r.status_code == 409 and r.json() == {"detail": "already_running"}


def test_full_line(app):
    add(browser(app))
    add(browser(app))
    r = add(browser(app))
    assert r.status_code == 429 and r.json() == {"detail": "busy"}


@pytest.mark.parametrize(
    "body, code",
    [
        ({"url": "https://vimeo.com/1", "target": "de"}, "bad_link"),
        ({"url": LINK, "target": "fr"}, "bad_language"),
    ],
)
def test_bad_requests_get_short_codes(app, body, code):
    r = browser(app).post("/translate/api/jobs", json=body)
    assert r.status_code == 400 and r.json() == {"detail": code}


def test_extra_fields_and_huge_links_refused(app):
    anna = browser(app)
    assert anna.post("/translate/api/jobs", json={"url": LINK, "target": "de", "x": 1}).status_code == 422
    assert anna.post("/translate/api/jobs", json={"url": "a" * 301, "target": "de"}).status_code == 422


def test_no_docs_pages(app):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert browser(app).get(path).status_code == 404


def test_empty_languages_refuse_to_start():
    with pytest.raises(RuntimeError):
        create_app("")


def test_missing_jetson_settings_refuse_to_start(tmp_path, monkeypatch):
    monkeypatch.delenv("TRANSLATE_JETSON_URL", raising=False)
    monkeypatch.delenv("TRANSLATE_JETSON_KEY_FILE", raising=False)
    with pytest.raises(RuntimeError):
        create_app("de", results_dir=tmp_path)



def test_languages_offered(app):
    assert browser(app).get("/translate/api/languages").json() == {"languages": ["de", "it"]}
