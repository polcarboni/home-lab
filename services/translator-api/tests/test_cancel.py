"""Step 3e: cancel a job; one active job per visitor (client tag)."""

import pytest
from fastapi.testclient import TestClient
from helpers import (
    FAKE, KEY, cancel, hang_with_pid, is_gone, job, post_job, read_pid, submit,
    wait_until_finished, wait_until_running,
)

from app.main import create_app


@pytest.fixture
def busy(tmp_path, monkeypatch):
    """A server whose worker is busy with a hanging job from visitor "other",
    so new jobs stay queued. Max 2 waiting."""
    monkeypatch.setenv("FAKE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("FAKE_MODE", "hang")
    with TestClient(create_app(KEY, "de,it", FAKE, tmp_path, max_waiting=2, timeout=30)) as c:
        wait_until_running(c, submit(c, "other"))
        yield c


# --- one active job per visitor ---


def test_queued_job_is_replaced(busy):
    old = submit(busy, "anna")
    new = submit(busy, "anna")
    assert job(busy, old)["status"] == "cancelled"
    assert job(busy, new)["status"] == "queued"


def test_running_job_blocks_a_new_one(busy):
    r = post_job(busy, "other")  # "other" has the running job
    assert r.status_code == 409
    assert r.json() == {"detail": "already running"}


def test_running_job_keeps_running_after_409(tmp_path):
    pidfile = tmp_path / "pid"
    with TestClient(create_app(KEY, "de,it", hang_with_pid(pidfile), tmp_path)) as c:
        first = submit(c, "anna")
        wait_until_running(c, first)
        pid = read_pid(pidfile)
        assert post_job(c, "anna").status_code == 409
        assert job(c, first)["status"] == "running"
        assert not is_gone(pid, seconds=0.3)  # still alive


def test_different_visitors_both_wait(busy):
    a = submit(busy, "anna")
    b = submit(busy, "bruno")
    assert job(busy, a)["status"] == job(busy, b)["status"] == "queued"


def test_replacing_works_when_line_is_full(busy):
    submit(busy, "anna")
    submit(busy, "bruno")  # line full (2 waiting)
    assert post_job(busy, "carla").status_code == 429
    assert post_job(busy, "anna").status_code == 202  # replaces anna's own place


def test_new_job_allowed_after_previous_finished(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("FAKE_SECONDS", "0")
    with TestClient(create_app(KEY, "de,it", FAKE, tmp_path)) as c:
        assert wait_until_finished(c, submit(c, "anna")) == "done"
        assert wait_until_finished(c, submit(c, "anna")) == "done"


# --- DELETE /v1/jobs/<id> ---


def test_cancel_queued_job_frees_its_place(busy):
    a = submit(busy, "anna")
    submit(busy, "bruno")  # line full
    r = cancel(busy, a)
    assert r.status_code == 200
    assert r.json() == {"id": a, "status": "cancelled"}
    assert post_job(busy, "carla").status_code == 202  # anna's place is free


def test_cancel_running_job_stops_translator_and_next_starts(tmp_path):
    pidfile = tmp_path / "pid"
    with TestClient(create_app(KEY, "de,it", hang_with_pid(pidfile), tmp_path)) as c:
        first = submit(c, "anna")
        wait_until_running(c, first)
        pid = read_pid(pidfile)
        second = submit(c, "bruno")
        pidfile.unlink()
        assert cancel(c, first).json()["status"] == "cancelled"
        assert is_gone(pid), "translator still running after cancel"
        wait_until_running(c, second)  # the worker moved on
        assert job(c, first)["status"] == "cancelled"  # not "failed"


def test_cancel_finished_job_changes_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("FAKE_SECONDS", "0")
    with TestClient(create_app(KEY, "de,it", FAKE, tmp_path)) as c:
        job_id = submit(c)
        assert wait_until_finished(c, job_id) == "done"
        r = cancel(c, job_id)
        assert r.status_code == 200
        assert r.json()["status"] == "done"


def test_cancel_unknown_job_is_404(busy):
    assert cancel(busy, "does-not-exist").status_code == 404


def test_cancel_needs_the_key(busy):
    job_id = submit(busy, "anna")
    assert busy.delete(f"/v1/jobs/{job_id}").status_code == 401
    assert job(busy, job_id)["status"] == "queued"
