"""Shared helpers for the job tests."""

import os
import secrets
import sys
import time
from pathlib import Path

KEY = "k" * 32
AUTH = {"Authorization": f"Bearer {KEY}"}
VIDEO = "dQw4w9WgXcQ"
FAKE = [sys.executable, str(Path(__file__).parent / "fake_translator.py")]


def post_job(client, visitor: str | None = None):
    # Each call is a new visitor unless one is given.
    body = {"video_id": VIDEO, "target": "de", "client": visitor or secrets.token_hex(8)}
    return client.post("/v1/jobs", json=body, headers=AUTH)


def submit(client, visitor: str | None = None) -> str:
    r = post_job(client, visitor)
    assert r.status_code == 202, r.text
    return r.json()["id"]


def job(client, job_id) -> dict:
    return client.get(f"/v1/jobs/{job_id}", headers=AUTH).json()


def cancel(client, job_id):
    return client.delete(f"/v1/jobs/{job_id}", headers=AUTH)


def wait_until_running(client, job_id, seconds=10) -> None:
    end = time.monotonic() + seconds
    while job(client, job_id)["status"] != "running":
        assert time.monotonic() < end, "job never started"
        time.sleep(0.05)


def wait_until_finished(client, job_id, seconds=10) -> str:
    # The job runs in the background: ask until it has ended.
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        current = job(client, job_id)["status"]
        if current in ("done", "failed", "cancelled"):
            return current
        time.sleep(0.05)
    raise AssertionError(f"job still {current} after {seconds} s")


def hang_with_pid(pidfile: Path) -> list[str]:
    # A "translator" that writes its process id, then hangs.
    return ["sh", "-c", f"echo $$ > {pidfile}; exec sleep 60"]


def read_pid(pidfile: Path, seconds=5) -> int:
    end = time.monotonic() + seconds
    while not pidfile.exists() or not pidfile.read_text().strip():
        assert time.monotonic() < end, "translator never wrote its pid"
        time.sleep(0.05)
    return int(pidfile.read_text())


def is_gone(pid: int, seconds=5) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)  # signal 0: only checks that the process exists
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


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
