#!/usr/bin/env python3
"""
Build the data for the pol-tube page: the newest videos of the channels in
channels.yml, written to web/videos.json. The page itself (web/index.html,
tube.css, tube.js) is fixed and reads that file.

- Videos shorter than --min-minutes (default 5) are dropped, which removes Shorts.
- No API key: yt-dlp lists each channel's uploads playlist (flat mode, nothing
  is downloaded); the RSS feed adds the publish dates.

Usage (from services/tube/):
    python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
    .venv/bin/python build_feed.py channels.yml -o web/videos.json

Re-run the script whenever you want to refresh the video lists.
"""
import argparse
import json
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

try:
    import yt_dlp
except ImportError:
    sys.exit("yt-dlp is required: pip install yt-dlp")

FEED_URL = "https://www.youtube.com/feeds/videos.xml?channel_id={}"
NS = {
    "a": "http://www.w3.org/2005/Atom",
    "yt": "http://www.youtube.com/xml/schemas/2015",
}

def load_channels(path: Path) -> list[dict]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    channels = []
    for i, entry in enumerate(data.get("channels", []), start=1):
        name = str(entry.get("name", "")).strip()
        cid = str(entry.get("id", "")).strip()
        if not name or not cid:
            print(f"Skipping entry #{i}: missing name or id", file=sys.stderr)
            continue
        if not (cid.startswith("UC") and len(cid) == 24):
            print(f"Warning: '{name}' has an unusual channel id: {cid}", file=sys.stderr)
        channels.append({"name": name, "id": cid})
    return channels


def fetch_uploads(channel: dict, scan: int) -> list[dict]:
    """List the newest `scan` uploads (id, title, duration) via yt-dlp.

    Uses the channel's "uploads" playlist (UC... -> UU...) in flat mode, so no
    per-video request is needed. Returns [] on failure.
    """
    url = "https://www.youtube.com/playlist?list=UU" + channel["id"][2:]
    opts = {
        "extract_flat": True,
        "skip_download": True,
        "playlistend": scan,
        "quiet": True,
        "no_warnings": True,
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as exc:
        print(f"Warning: could not list videos for '{channel['name']}': {exc}",
              file=sys.stderr)
        return []

    videos = []
    for e in (info or {}).get("entries") or []:
        if not e or not e.get("id"):
            continue
        videos.append({
            "id": e["id"],
            "title": e.get("title") or "",
            "duration": int(e["duration"]) if e.get("duration") else None,
        })
    return videos


def fetch_feed_dates(channel: dict) -> dict[str, str]:
    """Publish dates of the 15 newest videos from the RSS feed (best effort)."""
    req = urllib.request.Request(FEED_URL.format(channel["id"]),
                                 headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            root = ET.fromstring(resp.read())
    except Exception:
        return {}
    dates = {}
    for entry in root.findall("a:entry", NS):
        vid = entry.findtext("yt:videoId", namespaces=NS)
        if vid:
            dates[vid] = entry.findtext("a:published", default="", namespaces=NS)
    return dates


def build_channel(channel: dict, scan: int, min_seconds: int) -> dict:
    videos = fetch_uploads(channel, scan)
    dates = fetch_feed_dates(channel) if videos else {}
    kept = []
    for v in videos:
        # Drop Shorts / short clips. Live and upcoming streams have no
        # duration yet, so they are skipped as well.
        if v["duration"] is None or v["duration"] < min_seconds:
            continue
        v["published"] = dates.get(v["id"], "")
        kept.append(v)
    print(f"{channel['name']}: scanned {len(videos)}, kept {len(kept)}")
    return {**channel, "videos": kept}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("yaml_file", type=Path)
    p.add_argument("-o", "--output", type=Path, default=Path("web/videos.json"))
    p.add_argument("-n", "--scan", type=int, default=200,
                   help="newest uploads to scan per channel before filtering "
                        "(default: 200)")
    p.add_argument("-m", "--min-minutes", type=float, default=5,
                   help="drop videos shorter than this (default: 5; 0 = keep all)")
    args = p.parse_args()

    channels = load_channels(args.yaml_file)
    if not channels:
        sys.exit("No valid channels found.")

    min_seconds = int(args.min_minutes * 60)
    with ThreadPoolExecutor(max_workers=4) as pool:
        channels = list(pool.map(
            lambda c: build_channel(c, args.scan, min_seconds), channels))

    data = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "channels": channels,
    }
    args.output.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                           encoding="utf-8")
    print(f"Wrote {args.output}")

if __name__ == "__main__":
    main()
