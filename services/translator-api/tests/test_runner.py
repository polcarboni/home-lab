"""The runner (steps 3c, 3d): jobs run one at a time with the fake translator."""

import os
import stat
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


def job(client, job_id) -> dict:
    return client.get(f"/v1/jobs/{job_id}", headers=AUTH).json()


def wait_until_running(client, job_id, seconds=10) -> None:
    end = time.monotonic() + seconds
    while job(client, job_id)["status"] != "running":
        assert time.monotonic() < end, "job never started"
        time.sleep(0.05)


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
    assert "error" not in job(client, job_id)
    assert (tmp_path / "videos" / VIDEO / "de.mp4").exists()


def test_failing_translator_marks_failed(client, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "fail")
    job_id = submit(client)
    assert wait_until_finished(client, job_id) == "failed"
    assert job(client, job_id)["error"] == "translator_error"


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
        first = submit(c)
        assert wait_until_finished(c, first) == "failed"
        assert job(c, first)["error"] == "start_error"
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


# --- step 3d: limits and errors ---


def test_full_queue_is_busy(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("FAKE_MODE", "hang")  # the first job keeps the worker busy
    with TestClient(create_app(KEY, "de,it", FAKE, tmp_path, max_waiting=2, timeout=30)) as c:
        wait_until_running(c, submit(c))
        submit(c)  # waiting 1
        submit(c)  # waiting 2
        r = c.post("/v1/jobs", json={"video_id": VIDEO, "target": "de"}, headers=AUTH)
        assert r.status_code == 429
        assert r.json() == {"detail": "busy"}
    # leaving `with` stops the server: the hanging translator is stopped and
    # the 2 waiting jobs must not start afterwards
    time.sleep(0.5)
    assert fakes_alive(tmp_path) == 0


def fakes_alive(tmp_path) -> int:
    # fake translators still running for this test (their FAKE_DATA_DIR is tmp_path)
    count = 0
    for env_file in Path("/proc").glob("[0-9]*/environ"):
        try:
            if f"FAKE_DATA_DIR={tmp_path}\0".encode() in env_file.read_bytes():
                count += 1
        except OSError:
            pass  # process ended or not ours
    return count


def test_slow_job_times_out(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("FAKE_MODE", "hang")
    with TestClient(create_app(KEY, "de,it", FAKE, tmp_path, timeout=0.5)) as c:
        job_id = submit(c)
        assert wait_until_finished(c, job_id) == "failed"
        assert job(c, job_id)["error"] == "timeout"


def test_translator_output_goes_to_private_log(client, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "fail")
    job_id = submit(client)
    wait_until_finished(client, job_id)
    log = tmp_path / "logs" / "translator-api.log"
    text = log.read_text()
    assert "fake: translation failed" in text  # the translator's stderr
    assert job_id in text
    assert stat.S_IMODE(log.stat().st_mode) == 0o600
    # ...and none of it in the API answer
    assert "fake" not in str(job(client, job_id))


def test_shutdown_stops_the_translator(tmp_path):
    pidfile = tmp_path / "pid"
    # A "translator" that writes its process id, then hangs.
    hang = ["sh", "-c", f"echo $$ > {pidfile}; exec sleep 60"]
    with TestClient(create_app(KEY, "de,it", hang, tmp_path)) as c:
        wait_until_running(c, submit(c))
        end = time.monotonic() + 5
        while not pidfile.exists() or not pidfile.read_text().strip():
            assert time.monotonic() < end
            time.sleep(0.05)
        pid = int(pidfile.read_text())
    # server stopped: the process must be gone
    end = time.monotonic() + 5
    while True:
        try:
            os.kill(pid, 0)  # signal 0: only checks that the process exists
        except ProcessLookupError:
            break
        assert time.monotonic() < end, "translator still running after shutdown"
        time.sleep(0.05)


def test_bad_limits_refuse_to_start(tmp_path):
    with pytest.raises(RuntimeError):
        create_app(KEY, "de,it", FAKE, tmp_path, max_waiting=0)
