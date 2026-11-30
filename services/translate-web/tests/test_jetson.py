"""The worker against a fake Jetson: jobs go there one at a time, results come back."""

import time

from fastapi.testclient import TestClient

from app.main import create_app
from fakes import KEY, FakeJetson, fake_youtube, wait_for

LINK = "https://youtu.be/jNQXAC9IVRw"


def start(tmp_path, fake, keep=1800.0, give_up=0.3):
    app = create_app("de,it", keep=keep, results_dir=tmp_path / "results",
                     jetson=fake.jetson(give_up=give_up), video_info=fake_youtube())
    return TestClient(app, base_url="https://testserver")  # use with `with`: starts the worker


def add(client, target="de"):
    r = client.post("/translate/api/jobs", json={"url": LINK, "target": target})
    assert r.status_code == 202, r.text
    return r.json()["id"]


def test_done_job_has_video_and_subtitles_on_the_pi(tmp_path):
    fake = FakeJetson()
    with start(tmp_path, fake) as anna:
        job_id = add(anna)
        answer = wait_for(anna, job_id)
        assert answer["status"] == "done"
        base = f"/translate/api/jobs/{job_id}/files"
        assert answer["video"] == f"{base}/video.mp4"
        assert answer["subtitles"] == [
            {"lang": "en", "url": f"{base}/video.en.vtt"},
            {"lang": "de", "url": f"{base}/video.de.vtt"},
        ]
        assert 1790 < answer["expires_in"] <= 1800
        r = anna.get(answer["video"])
        assert r.status_code == 200 and r.content == b"content of video.mp4"
        assert r.headers["content-type"] == "video/mp4"
        assert (tmp_path / "results" / job_id / "video.mp4").exists()
        # the Jetson's copy was deleted
        assert ("DELETE", "/v1/jobs/remote1") in fake.calls


def test_video_can_be_played_from_the_middle(tmp_path):
    with start(tmp_path, FakeJetson()) as anna:
        answer = wait_for(anna, add(anna))
        r = anna.get(answer["video"], headers={"Range": "bytes=11-"})
        assert r.status_code == 206 and r.content == b"video.mp4"


def test_only_the_owner_gets_the_files(tmp_path):
    with start(tmp_path, FakeJetson()) as anna:
        answer = wait_for(anna, add(anna))
        bruno = TestClient(anna.app, base_url="https://testserver")
        assert bruno.get(answer["video"]).status_code == 404
        assert anna.get(f"/translate/api/jobs/{answer['id']}/files/../main.py").status_code == 404
        assert anna.get(f"/translate/api/jobs/{answer['id']}/files/other.mp4").status_code == 404


def test_jobs_go_to_the_jetson_one_at_a_time(tmp_path):
    fake = FakeJetson(polls=3)
    with start(tmp_path, fake) as anna:
        bruno = TestClient(anna.app, base_url="https://testserver")
        first, second = add(anna), add(bruno)
        assert wait_for(bruno, second, ("running",))  # second starts only after first is done
        assert wait_for(anna, first)["status"] == "done"
        posts = [i for i, c in enumerate(fake.calls) if c[0] == "POST"]
        deletes = [i for i, c in enumerate(fake.calls) if c == ("DELETE", "/v1/jobs/remote1")]
        assert posts[1] > deletes[0]  # second POST after the first job was collected
        assert wait_for(bruno, second)["status"] == "done"


def test_busy_jetson_is_retried(tmp_path):
    fake = FakeJetson(busy_first=3)
    with start(tmp_path, fake) as anna:
        assert wait_for(anna, add(anna))["status"] == "done"
        assert [c[0] for c in fake.calls[:4]] == ["POST"] * 4


def test_jetson_timeout_reaches_the_page(tmp_path):
    with start(tmp_path, FakeJetson(outcome="failed", error="timeout")) as anna:
        answer = wait_for(anna, add(anna))
        assert answer == {"id": answer["id"], "status": "failed", "error": "timeout"}


def test_other_jetson_errors_are_generic(tmp_path):
    with start(tmp_path, FakeJetson(outcome="failed", error="translator_error")) as anna:
        assert wait_for(anna, add(anna))["error"] == "failed"


def test_jetson_down(tmp_path):
    with start(tmp_path, FakeJetson(down=True), give_up=0.1) as anna:
        assert wait_for(anna, add(anna))["error"] == "not_available"


def test_cancel_while_running_cancels_on_the_jetson(tmp_path):
    fake = FakeJetson(polls=1000)
    with start(tmp_path, fake) as anna:
        job_id = add(anna)
        wait_for(anna, job_id, ("running",))
        time.sleep(0.1)  # the worker has sent it
        assert anna.delete(f"/translate/api/jobs/{job_id}").json()["status"] == "cancelled"
        end = time.monotonic() + 3
        while "remote1" not in fake.cancelled:
            assert time.monotonic() < end, "not cancelled on the Jetson"
            time.sleep(0.02)
        time.sleep(0.1)
        # exactly one DELETE: a second one right away raced the Jetson's worker
        assert fake.calls.count(("DELETE", "/v1/jobs/remote1")) == 1


def test_odd_file_names_from_the_jetson_fail_the_job(tmp_path):
    with start(tmp_path, FakeJetson(files=["../../etc/passwd"])) as anna:
        assert wait_for(anna, add(anna))["status"] == "failed"
    assert not (tmp_path / "etc").exists()


def test_new_request_deletes_the_previous_video(tmp_path):
    with start(tmp_path, FakeJetson()) as anna:
        first = add(anna)
        wait_for(anna, first)
        assert (tmp_path / "results" / first).exists()
        second = add(anna, "it")
        assert not (tmp_path / "results" / first).exists()
        assert anna.get(f"/translate/api/jobs/{first}").status_code == 404
        wait_for(anna, second)


def test_video_expires(tmp_path):
    with start(tmp_path, FakeJetson(), keep=0.3) as anna:
        job_id = add(anna)
        wait_for(anna, job_id)
        end = time.monotonic() + 5
        while anna.get(f"/translate/api/jobs/{job_id}").status_code != 404:
            assert time.monotonic() < end, "not expired"
            time.sleep(0.05)
        assert not (tmp_path / "results" / job_id).exists()


def test_start_empties_old_results(tmp_path):
    old = tmp_path / "results" / "old-job"
    old.mkdir(parents=True)
    (old / "video.mp4").write_bytes(b"x")
    with start(tmp_path, FakeJetson()):
        assert not old.exists()


def test_key_goes_only_to_the_jetson(tmp_path):
    fake = FakeJetson()
    with start(tmp_path, fake) as anna:
        answer = wait_for(anna, add(anna))
        assert KEY not in str(answer)


def test_download_saves_with_a_readable_name(tmp_path):
    with start(tmp_path, FakeJetson()) as anna:
        answer = wait_for(anna, add(anna))
        r = anna.get(answer["video"], params={"download": 1})
        assert r.status_code == 200 and r.content == b"content of video.mp4"
        assert r.headers["content-disposition"] == 'attachment; filename="jNQXAC9IVRw-de.mp4"'
        sub = anna.get(answer["subtitles"][1]["url"], params={"download": 1})
        assert sub.headers["content-disposition"] == 'attachment; filename="jNQXAC9IVRw-de.de.vtt"'
        # playing (no ?download) stays inline
        assert "content-disposition" not in anna.get(answer["video"]).headers
        # and only for the owner
        bruno = TestClient(anna.app, base_url="https://testserver")
        assert bruno.get(answer["video"], params={"download": 1}).status_code == 404
