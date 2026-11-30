"""The fake translator itself behaves as the runner tests will expect."""

import json
import subprocess
import sys
from pathlib import Path

FAKE = Path(__file__).parent / "fake_translator.py"
URL = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


def run(tmp_path, mode, *args, timeout=10):
    env = {"FAKE_MODE": mode, "FAKE_SECONDS": "0", "FAKE_DATA_DIR": str(tmp_path)}
    return subprocess.run(
        [sys.executable, str(FAKE), *args], env=env, capture_output=True, timeout=timeout
    )


def test_ok_writes_output_and_job_json(tmp_path):
    r = run(tmp_path, "ok", "--url", URL, "--targets", "de", "--end", "30")
    assert r.returncode == 0
    folder = tmp_path / "videos" / "dQw4w9WgXcQ"
    assert json.loads((folder / "job.json").read_text())["outputs"] == ["output.mkv"]
    assert (folder / "output.mkv").exists()


def test_mp4_with_name_writes_video_and_subtitles(tmp_path):
    r = run(tmp_path, "ok", "--url", URL, "--targets", "de", "--output-name", "video", "--format", "mp4")
    assert r.returncode == 0
    folder = tmp_path / "videos" / "dQw4w9WgXcQ"
    names = ["video.mp4", "video.en.vtt", "video.de.vtt"]
    assert json.loads((folder / "job.json").read_text())["outputs"] == names
    assert all((folder / n).exists() for n in names)


def test_fail_exits_1_and_writes_nothing(tmp_path):
    r = run(tmp_path, "fail", "--url", URL, "--targets", "de")
    assert r.returncode == 1
    assert not (tmp_path / "videos").exists()


def test_url_without_id_exits_2(tmp_path):
    r = run(tmp_path, "ok", "--url", "https://www.youtube.com/", "--targets", "de")
    assert r.returncode == 2
