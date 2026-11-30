"""The runner (step 3c): jobs are executed one at a time with the fake translator."""

import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

KEY = "k" * 32
AUTH = {"Authorization": f"Bearer {KEY}"}
VIDEO = "dQw4w9WgXcQ"
FAKE = [sys.executable, str(Path(__file__).parent / "fake_translator.py")]


@pytest.fixture
def client(tmp_path, monkeypatch):
    # The fake translator reads these; the runner passes its environment down.
    monkeypatch.setenv("FAKE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("FAKE_SECONDS", "0")
    # `with`: starts the app's lifespan, which starts the worker thread
    with TestClient(create_app(KEY, "de,it", FAKE, tmp_path)) as c:
        yield c


def submit(client) -> str:
    r = client.post("/v1/jobs", json={"video_id": VIDEO, "target": "de"}, headers=AUTH)
    assert r.status_code == 202
    return r.json()["id"]


def wait_until_finished(client, job_id, seconds=10) -> str:
    # The job runs in the background: ask until it's done or failed.
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        current = client.get(f"/v1/jobs/{job_id}", headers=AUTH).json()["status"]
        if current in ("done", "failed"):
            return current
        time.sleep(0.05)
    raise AssertionError(f"job still {current} after {seconds} s")


def test_job_runs_to_done(client, tmp_path):
    job_id = submit(client)
    assert wait_until_finished(client, job_id) == "done"
    assert (tmp_path / "videos" / VIDEO / "de.mp4").exists()


def test_failing_translator_marks_failed(client, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "fail")
    assert wait_until_finished(client, submit(client)) == "failed"


def test_old_files_are_removed_first(client, tmp_path):
    folder = tmp_path / "videos" / VIDEO
    folder.mkdir(parents=True)
    (folder / "old.mp4").write_bytes(b"from an earlier job")
    assert wait_until_finished(client, submit(client)) == "done"
    assert not (folder / "old.mp4").exists()
    assert (folder / "de.mp4").exists()


def test_jobs_run_in_order(client):
    ids = [submit(client) for _ in range(3)]
    assert [wait_until_finished(client, i) for i in ids] == ["done"] * 3


def test_missing_program_marks_failed_and_worker_survives(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_DATA_DIR", str(tmp_path))
    with TestClient(create_app(KEY, "de,it", ["/no/such/program"], tmp_path)) as c:
        assert wait_until_finished(c, submit(c)) == "failed"
        assert wait_until_finished(c, submit(c)) == "failed"  # worker still running


def test_translator_does_not_get_the_key(tmp_path, monkeypatch):
    # A "translator" that fails if the key is in its environment.
    monkeypatch.setenv("TRANSLATOR_API_KEY", KEY)
    check = [sys.executable, "-c", "import os, sys; sys.exit('TRANSLATOR_API_KEY' in os.environ)"]
    with TestClient(create_app(KEY, "de,it", check, tmp_path)) as c:
        assert wait_until_finished(c, submit(c)) == "done"


def test_empty_command_refuses_to_start(tmp_path):
    with pytest.raises(RuntimeError):
        create_app(KEY, "de,it", [], tmp_path)
