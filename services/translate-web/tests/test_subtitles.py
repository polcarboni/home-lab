"""Download with the subtitles inside the MP4 (needs ffmpeg, like the Pi)."""

import json
import shutil
import subprocess

import pytest

from fakes import FakeJetson, wait_for
from test_jetson import add, start

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")

VTT = "WEBVTT\n\n00:00.000 --> 00:01.500\n{}\n"


@pytest.fixture(scope="module")
def real_files(tmp_path_factory) -> dict:
    """A 2 s video with sound and two subtitle files, made with ffmpeg."""
    folder = tmp_path_factory.mktemp("media")
    video = folder / "video.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error",
         "-f", "lavfi", "-i", "testsrc=duration=2:size=160x90:rate=10",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(video)],
        check=True,
    )
    return {
        "video.mp4": video.read_bytes(),
        "video.en.vtt": VTT.format("Hello").encode(),
        "video.de.vtt": VTT.format("Hallo").encode(),
    }


def streams(path) -> list[dict]:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "stream=codec_type,codec_name:stream_tags=language:stream_disposition=default",
         "-of", "json", str(path)],
        check=True, capture_output=True, text=True,
    ).stdout
    return json.loads(out)["streams"]


def test_download_with_subtitles_inside(tmp_path, real_files):
    with start(tmp_path, FakeJetson(contents=real_files)) as anna:
        answer = wait_for(anna, add(anna))
        r = anna.get(answer["video"], params={"download": 1, "subtitles": 1})
        assert r.status_code == 200
        assert r.headers["content-disposition"] == 'attachment; filename="jNQXAC9IVRw-de-subtitles.mp4"'
        saved = tmp_path / "got.mp4"
        saved.write_bytes(r.content)
        s = streams(saved)
        assert [x["codec_type"] for x in s] == ["video", "audio", "subtitle", "subtitle"]
        subs = [x for x in s if x["codec_type"] == "subtitle"]
        assert [x["tags"]["language"] for x in subs] == ["deu", "eng"]  # translated first
        assert [x["disposition"]["default"] for x in subs] == [1, 0]    # and switched on
        # made once, kept with the result, deleted with it
        made = tmp_path / "results" / answer["id"] / "video.subtitled.mp4"
        assert made.exists()
        anna.delete(f"/translate/api/jobs/{answer['id']}")
        assert not made.exists()


def test_without_the_flag_the_video_is_unchanged(tmp_path, real_files):
    with start(tmp_path, FakeJetson(contents=real_files)) as anna:
        answer = wait_for(anna, add(anna))
        r = anna.get(answer["video"], params={"download": 1})
        assert r.content == real_files["video.mp4"]
        assert [x["codec_type"] for x in streams_of(tmp_path, r.content)] == ["video", "audio"]


def streams_of(tmp_path, content: bytes) -> list[dict]:
    path = tmp_path / "check.mp4"
    path.write_bytes(content)
    return streams(path)


def test_not_for_other_visitors(tmp_path, real_files):
    from fastapi.testclient import TestClient
    with start(tmp_path, FakeJetson(contents=real_files)) as anna:
        answer = wait_for(anna, add(anna))
        bruno = TestClient(anna.app, base_url="https://testserver")
        assert bruno.get(answer["video"], params={"download": 1, "subtitles": 1}).status_code == 404
