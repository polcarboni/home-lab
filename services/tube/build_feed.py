#!/usr/bin/env python3
"""
Build the data for the pol-tube page: the newest videos of the channels in
channels.yml, written to videos.json (on the Pi: /srv/tube/data/videos.json).
The page itself (index.html, tube.css, tube.js) lives in the private website
repo (tools/tube/) and reads that file.

- Videos shorter than --min-minutes (default 5) are dropped, which removes Shorts.
- All of a channel's videos, without asking YouTube for all of them every run:
  a channel gets a full scan once (new channel, new `lang:`, or --full), then
  only its --scan newest uploads are read and merged with the videos already
  in the output file. A channel with `scan: N` in channels.yml keeps only its
  N newest instead (news channels: old news isn't worth keeping).
- No API key: yt-dlp lists each channel's uploads playlist (flat mode, nothing
  is downloaded); the RSS feed adds the publish dates and the original titles
  of the newest videos.
- Dates: exact from the RSS feed (15 newest), else the date saved in the last
  run, else yt-dlp's approximate date (from YouTube's "3 weeks ago" text, so
  the older the video, the rougher). Approximate dates get "approx": true.
  yt-dlp reads that text only in English, so a channel with `lang:` is listed
  a second time in English for the dates.
- Titles: yt-dlp asks YouTube in English by default, so a channel that also
  gives its videos English titles shows those. An optional `lang:` per channel
  in channels.yml (e.g. `it`, `de`) asks in that language instead.

Usage (from services/tube/):
    python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
    .venv/bin/python build_feed.py channels.yml -o ~/website/tools/tube/videos.json   # for the preview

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
        channel = {"name": name, "id": cid}
        lang = str(entry.get("lang", "")).strip()
        if lang:
            channel["lang"] = lang       # titles in this language (see top)
        if entry.get("scan"):
            channel["scan"] = int(entry["scan"])   # only the N newest (see top)
        channels.append(channel)
    return channels


def fetch_uploads(channel: dict, scan: int | None) -> list[dict]:
    """List the newest `scan` uploads (all of them if None) via yt-dlp.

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
        # A date for every entry, worked out from "3 weeks ago" (see top)
        "extractor_args": {"youtubetab": {"approximate_date": [""]}},
    }
    if channel.get("lang"):
        opts["extractor_args"]["youtube"] = {"lang": [channel["lang"]]}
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
            "timestamp": e.get("timestamp"),     # approximate, may be None
        })
    return videos


def fetch_feed(channel: dict) -> dict[str, dict]:
    """Publish date and original title of the 15 newest videos from the RSS
    feed (best effort). The feed is not translated, unlike yt-dlp's titles."""
    req = urllib.request.Request(FEED_URL.format(channel["id"]),
                                 headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            root = ET.fromstring(resp.read())
    except Exception:
        return {}
    feed = {}
    for entry in root.findall("a:entry", NS):
        vid = entry.findtext("yt:videoId", namespaces=NS)
        if vid:
            feed[vid] = {
                "published": entry.findtext("a:published", default="", namespaces=NS),
                "title": entry.findtext("a:title", default="", namespaces=NS),
            }
    return feed


def set_date(video: dict, exact: str, saved: dict) -> None:
    """Pick the video's date: exact (RSS) > saved last run > approximate.

    A saved approximate date beats a new one: it was worked out when the
    video was younger ("3 days ago" instead of "1 month ago").
    """
    ts = video.pop("timestamp", None)
    if exact:
        video["published"], approx = exact, False
    elif saved.get("published"):
        video["published"], approx = saved["published"], saved.get("approx", False)
    elif ts:
        video["published"] = datetime.fromtimestamp(ts, timezone.utc).isoformat()
        approx = True
    else:
        video["published"], approx = "", False
    if approx:
        video["approx"] = True


def build_channel(channel: dict, scan: int, min_seconds: int,
                  previous: dict[str, dict], full: bool) -> dict:
    prev = previous.get(channel["id"], {})
    old = prev.get("videos", [])
    if channel.get("scan"):
        mode, limit = "newest", channel["scan"]          # no history kept
    elif (not full and prev.get("complete")
          and prev.get("lang") == channel.get("lang")):
        mode, limit = "update", scan                     # newest + saved list
    else:
        # New channel, title language changed, or --full: read every upload
        mode, limit = "full", None

    videos = fetch_uploads(channel, limit)
    if not videos:
        # Listing failed (old yt-dlp, YouTube block, network): keep the videos
        # from the last good run instead of showing an empty channel.
        print(f"{channel['name']}: listing failed, kept {len(old)} from the last run",
              file=sys.stderr)
        # Still complete only if the saved list fits this channel's settings
        return {**channel, "videos": old, "failed": True,
                "complete": mode == "update"}
    if channel.get("lang"):
        # Approximate dates only come with English listings (see top)
        english = {v["id"]: v["timestamp"]
                   for v in fetch_uploads({**channel, "lang": ""}, limit)}
        for v in videos:
            v["timestamp"] = english.get(v["id"])
    feed = fetch_feed(channel) if videos else {}
    saved = {v["id"]: v for v in old}
    kept = []
    for v in videos:
        # Drop Shorts / short clips. Live and upcoming streams have no
        # duration yet, so they are skipped as well.
        if v["duration"] is None or v["duration"] < min_seconds:
            continue
        f = feed.get(v["id"], {})
        v["title"] = f.get("title") or v["title"]   # original language if known
        set_date(v, f.get("published", ""), saved.get(v["id"], {}))
        kept.append(v)
    added = 0
    if mode == "update":
        # Older videos come from the saved list. Their ids weren't in this
        # scan (it read only the newest), so nothing is listed twice.
        seen = {v["id"] for v in videos}
        older = [v for v in old if v["id"] not in seen]
        added = len(kept)
        kept += older
    print(f"{channel['name']}: {mode} scan of {len(videos)}, kept {len(kept)}"
          + (f" (from this scan: {added})" if mode == "update" else ""))
    # complete: holds all of the channel's videos, so the next run can update
    return {**channel, "videos": kept, "complete": mode != "newest"}


def load_previous(path: Path) -> dict[str, dict]:
    """Channels by id from the last written file ({} if none or unreadable)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {c["id"]: c for c in data.get("channels", [])}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("yaml_file", type=Path)
    p.add_argument("-o", "--output", type=Path, default=Path("videos.json"))
    p.add_argument("-n", "--scan", type=int, default=200,
                   help="newest uploads to read per channel in an update "
                        "(default: 200)")
    p.add_argument("--full", action="store_true",
                   help="read every upload of every channel again (slow; "
                        "drops videos deleted on YouTube)")
    p.add_argument("-m", "--min-minutes", type=float, default=5,
                   help="drop videos shorter than this (default: 5; 0 = keep all)")
    args = p.parse_args()

    channels = load_channels(args.yaml_file)
    if not channels:
        sys.exit("No valid channels found.")

    min_seconds = int(args.min_minutes * 60)
    previous = load_previous(args.output)
    with ThreadPoolExecutor(max_workers=4) as pool:
        channels = list(pool.map(
            lambda c: build_channel(c, args.scan, min_seconds, previous, args.full),
            channels))

    failed = [c["name"] for c in channels if c.pop("failed", False)]
    if len(failed) == len(channels):
        # Nothing new at all: leave the file exactly as it is (also its
        # "generated" time, so the page doesn't claim a fresh update).
        sys.exit(f"All channels failed: {args.output} left unchanged.")

    data = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "channels": channels,
    }
    # Write to a temporary file, then rename: the web server never sees a
    # half-written file.
    tmp = args.output.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(args.output)
    print(f"Wrote {args.output}")
    if failed:
        # Exit code 1: the timer's run shows as failed (systemctl, journal),
        # although the page was updated for the other channels.
        sys.exit("Kept the last good list for: " + ", ".join(failed))


if __name__ == "__main__":
    main()
