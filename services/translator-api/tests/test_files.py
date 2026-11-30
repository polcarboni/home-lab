"""Step 4: finished files are collected per job, downloaded, deleted."""

import json
import sys
import time

import pytest
from fastapi.testclient import TestClient
from helpers import AUTH, FAKE, KEY, VIDEO, cancel, job, submit, wait_until_finished

from app.main import FIXED_ARGS, create_app

NAMES = ["video.mp4", "video.en.vtt", "video.de.vtt"]


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("FAKE_SECONDS", "0")
    return monkeypatch


@pytest.fixture
def client(tmp_path, env):
    with TestClient(create_app(KEY, "de,it", FAKE, tmp_path)) as c:
        yield c


def download(client, job_id, name):
    return client.get(f"/v1/jobs/{job_id}/files/{name}", headers=AUTH)


def test_done_job_lists_and_serves_its_files(client):
    job_id = submit(client)
    assert wait_until_finished(client, job_id) == "done"
    assert job(client, job_id)["files"] == NAMES
    r = download(client, job_id, "video.mp4")
    assert r.status_code == 200
    assert r.content == b"fake video"
    assert download(client, job_id, "video.de.vtt").text == "WEBVTT\n"


def test_translator_folder_is_deleted_after_the_job(client, tmp_path):
    wait_until_finished(client, submit(client))
    assert not (tmp_path / "videos" / VIDEO).exists()  # work files gone (D6)


@pytest.mark.parametrize("name", ["source.mp4", "job.json", "nothing.mp4", "%2e%2e%2fjob.json"])
def test_only_listed_files_can_be_downloaded(client, name):
    job_id = submit(client)
    wait_until_finished(client, job_id)
    assert download(client, job_id, name).status_code == 404


def test_no_download_before_done(tmp_path, env):
    env.setenv("FAKE_MODE", "hang")
    with TestClient(create_app(KEY, "de,it", FAKE, tmp_path, timeout=30)) as c:
        job_id = submit(c)
        assert download(c, job_id, "video.mp4").status_code == 404
    assert download(c, "unknown", "video.mp4").status_code == 404


def test_download_needs_the_key(client):
    job_id = submit(client)
    wait_until_finished(client, job_id)
    assert client.get(f"/v1/jobs/{job_id}/files/video.mp4").status_code == 401


def test_two_jobs_same_video_keep_their_own_files(client):
    first = submit(client)
    wait_until_finished(client, first)
    second = submit(client)
    wait_until_finished(client, second)
    # The second job cleared videos/<id>/, but the first job's copy is untouched.
    assert download(client, first, "video.mp4").status_code == 200
    assert download(client, second, "video.mp4").status_code == 200


@pytest.mark.parametrize(
    "outputs",
    [
        "none",                          # no job.json at all
        "[]",                            # empty list
        '["../../../etc/passwd"]',       # a path, not a name
        '["/etc/passwd"]',
        '[".hidden"]',
        '["missing.mp4"]',               # listed but not there
        '"video.mp4"',                   # not a list
    ],
)
def test_bad_output_list_fails_the_job(tmp_path, env, outputs):
    env.setenv("FAKE_OUTPUTS", outputs)
    with TestClient(create_app(KEY, "de,it", FAKE, tmp_path)) as c:
        job_id = submit(c)
        assert wait_until_finished(c, job_id) == "failed"
        assert job(c, job_id)["error"] == "no_output"
        assert not (tmp_path / "jobs" / job_id).exists()


def test_symlinked_output_is_refused(tmp_path, env):
    # A "translator" that lists a symlink to a file outside its folder.
    script = (
        "import os, json, pathlib; "
        f"d = pathlib.Path({str(tmp_path)!r}) / 'videos' / {VIDEO!r}; d.mkdir(parents=True); "
        "os.symlink('/etc/hostname', d / 'video.mp4'); "
        "(d / 'job.json').write_text(json.dumps({'outputs': ['video.mp4']}))"
    )
    with TestClient(create_app(KEY, "de,it", [sys.executable, "-c", script], tmp_path)) as c:
        job_id = submit(c)
        assert wait_until_finished(c, job_id) == "failed"
        assert job(c, job_id)["error"] == "no_output"


def test_fixed_options_are_passed(tmp_path):
    argsfile = tmp_path / "args.json"
    record = [
        sys.executable, "-c",
        f"import sys, json; open({str(argsfile)!r}, 'w').write(json.dumps(sys.argv[1:]))",
    ]
    with TestClient(create_app(KEY, "de,it", record, tmp_path)) as c:
        wait_until_finished(c, submit(c))
    args = json.loads(argsfile.read_text())
    assert args == [
        "--url", f"https://www.youtube.com/watch?v={VIDEO}", "--targets", "de", *FIXED_ARGS,
    ]
    assert "--end" in args and "30" in args and "video" in args


def test_uncollected_job_is_deleted_after_keep_time(tmp_path, env):
    with TestClient(create_app(KEY, "de,it", FAKE, tmp_path, keep=0.5)) as c:
        job_id = submit(c)
        wait_until_finished(c, job_id)
        assert (tmp_path / "jobs" / job_id).exists()
        end = time.monotonic() + 5
        while c.get(f"/v1/jobs/{job_id}", headers=AUTH).status_code != 404:
            assert time.monotonic() < end, "job not cleaned up"
            time.sleep(0.1)
        assert not (tmp_path / "jobs" / job_id).exists()


def test_visitor_can_ask_again_after_cleanup(tmp_path, env):
    with TestClient(create_app(KEY, "de,it", FAKE, tmp_path)) as c:
        first = submit(c, "anna")
        wait_until_finished(c, first)
        cancel(c, first)  # deleted
        assert wait_until_finished(c, submit(c, "anna")) == "done"


def test_startup_deletes_files_from_before_a_restart(tmp_path, env):
    old = tmp_path / "jobs" / "old-job"
    old.mkdir(parents=True)
    (old / "video.mp4").write_bytes(b"x")
    with TestClient(create_app(KEY, "de,it", FAKE, tmp_path)):
        assert not old.exists()


def test_bad_keep_refuses_to_start(tmp_path):
    with pytest.raises(RuntimeError):
        create_app(KEY, "de,it", FAKE, tmp_path, keep=0)
