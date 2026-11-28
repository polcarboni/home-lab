"""Fake translator CLI for tests (ADR 0013, step 3b).

Stands in for the real `python -m app.main` inside youtube-translator:stable,
so the runner (step 3c) can be tested on the laptop: no GPU, no download.

Called like the real one:
    python fake_translator.py --url https://www.youtube.com/watch?v=<id> --targets de

Behaviour, chosen by environment variables (set by the tests):
    FAKE_MODE     ok (default) | fail | hang
    FAKE_SECONDS  how long "ok" and "fail" take, default 0.1
    FAKE_DATA_DIR where videos/<id>/ is written, default ./data

Other flags (--end 30 --fast-cut ...) are accepted and ignored: the real
flags are checked against the translator repo before step 5.
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--targets", required=True)
    args, _ignored = parser.parse_known_args()

    video_ids = parse_qs(urlparse(args.url).query).get("v", [])
    if len(video_ids) != 1:
        print("fake: no video id in --url", file=sys.stderr)
        return 2
    video_id = video_ids[0]
    lang = args.targets.split(",")[0]

    mode = os.environ.get("FAKE_MODE", "ok")
    seconds = float(os.environ.get("FAKE_SECONDS", "0.1"))

    if mode == "hang":
        time.sleep(3600)  # for the timeout test (step 3d): the runner must kill it
        return 0

    time.sleep(seconds)

    if mode == "fail":
        print("fake: translation failed", file=sys.stderr)
        return 1

    out = Path(os.environ.get("FAKE_DATA_DIR", "data")) / "videos" / video_id
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{lang}.mp4").write_bytes(b"fake video")
    # job.json lists the files the API may hand out (ADR 0013 "Output").
    (out / "job.json").write_text(json.dumps({"outputs": [f"{lang}.mp4"]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
