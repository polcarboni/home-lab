"""The runner (steps 3c, 3d): jobs run one at a time with the fake translator."""

import stat
import sys
import time

import pytest
from fastapi.testclient import TestClient
from helpers import (
    AUTH, FAKE, KEY, VIDEO, fakes_alive, hang_with_pid, is_gone, job, post_job,
    read_pid, submit, wait_until_finished, wait_until_running,
)

from app.main import create_app


@pytest.fixture
def client(tmp_path, monkeypatch):
    # The fake translator reads these; the runner passes its environment down.
    monkeypatch.setenv("FAKE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("FAKE_SECONDS", "0")
    # `with`: starts the app's lifespan, which starts the worker thread
    with TestClient(create_app(KEY, "de,it", FAKE, tmp_path)) as c:
        yield c


def test_job_runs_to_done(client, tmp_path):
    job_id = submit(client)
    assert wait_until_finished(client, job_id) == "done"
    assert "error" not in job(client, job_id)
    assert (tmp_path / "jobs" / job_id / "video.mp4").exists()


def test_failing_translator_marks_failed(client, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "fail")
    job_id = submit(client)
    assert wait_until_finished(client, job_id) == "failed"
    assert job(client, job_id)["error"] == "translator_error"


def test_old_files_are_removed_first(client, tmp_path):
    folder = tmp_path / "videos" / VIDEO
    folder.mkdir(parents=True)
    (folder / "job.json").write_text('{"outputs": ["old.mp4"]}')  # from an earlier job
    (folder / "old.mp4").write_bytes(b"from an earlier job")
    job_id = submit(client)
    assert wait_until_finished(client, job_id) == "done"
    assert job(client, job_id)["files"] == ["video.mp4", "video.en.vtt", "video.de.vtt"]
    assert not (tmp_path / "jobs" / job_id / "old.mp4").exists()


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
    # A "translator" that writes down whether it can see the key.
    monkeypatch.setenv("TRANSLATOR_API_KEY", KEY)
    seen = tmp_path / "seen"
    check = [
        sys.executable, "-c",
        f"import os; open({str(seen)!r}, 'w').write(str('TRANSLATOR_API_KEY' in os.environ))",
    ]
    with TestClient(create_app(KEY, "de,it", check, tmp_path)) as c:
        wait_until_finished(c, submit(c))
    assert seen.read_text() == "False"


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
        r = post_job(c)
        assert r.status_code == 429
        assert r.json() == {"detail": "busy"}
    # leaving `with` stops the server: the hanging translator is stopped and
    # the 2 waiting jobs must not start afterwards
    time.sleep(0.5)
    assert fakes_alive(tmp_path) == 0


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
    with TestClient(create_app(KEY, "de,it", hang_with_pid(pidfile), tmp_path)) as c:
        wait_until_running(c, submit(c))
        pid = read_pid(pidfile)
    # server stopped: the process must be gone
    assert is_gone(pid), "translator still running after shutdown"


def test_bad_limits_refuse_to_start(tmp_path):
    with pytest.raises(RuntimeError):
        create_app(KEY, "de,it", FAKE, tmp_path, max_waiting=0)
