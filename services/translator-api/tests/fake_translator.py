"""Fake translator CLI for tests (ADR 0013, step 3b).

Stands in for the real `python -m app.main` inside youtube-translator:stable,
so the runner (step 3c) can be tested on the laptop: no GPU, no download.

Called like the real one:
    python fake_translator.py --url https://www.youtube.com/watch?v=<id> --targets de

Behaviour, chosen by environment variables (set by the tests):
    FAKE_MODE     ok (default) | fail | hang
    FAKE_SECONDS  how long "ok" and "fail" take, default 0.1
    FAKE_DATA_DIR where videos/<id>/ is written, default ./data
    FAKE_OUTPUTS  JSON list written as job.json "outputs" instead of the real
                  names (to test bad output lists); "none" = write no job.json

Like the real translator: --output-name sets the file name (default: here
"output", the real one uses the video title), --format mkv | mp4. With mp4,
subtitles are separate <name>.<lang>.vtt files (source "en" first).
Other flags (--end 30 --fast-cut --single-audio) are accepted and ignored.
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
    parser.add_argument("--output-name", default="output")
    parser.add_argument("--format", choices=["mkv", "mp4"], default="mkv")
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
    name = args.output_name
    (out / "source.mp4").write_bytes(b"fake source")  # work file, never handed out
    (out / f"{name}.{args.format}").write_bytes(b"fake video")
    outputs = [f"{name}.{args.format}"]
    if args.format == "mp4":
        for sub_lang in ("en", lang):
            (out / f"{name}.{sub_lang}.vtt").write_text("WEBVTT\n")
            outputs.append(f"{name}.{sub_lang}.vtt")

    fake_outputs = os.environ.get("FAKE_OUTPUTS")
    if fake_outputs == "none":
        return 0
    if fake_outputs:
        outputs = json.loads(fake_outputs)
    # job.json lists the files the API may hand out (ADR 0013 "Output").
    (out / "job.json").write_text(json.dumps({"source_lang": "en", "outputs": outputs}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
