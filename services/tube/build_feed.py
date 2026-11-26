#!/usr/bin/env python3
"""
Generate a static HTML page from a YAML list of YouTube channels.

- One button per channel.
- Selecting a channel opens an embedded player (paused) plus a grid of the
  channel's videos; more are loaded as you scroll down.
- Clicking a video loads it in the player (paused) and scrolls it into view.
- Videos shorter than --min-minutes (default 5) are dropped, which removes Shorts.
- Links to youtube.com inside the player are deactivated (sandboxed iframe).

Usage:
    pip install pyyaml yt-dlp
    python generate_channels_page.py channels.yaml -o index.html
    python -m http.server 8000      # then open http://localhost:8000

Re-run the script whenever you want to refresh the video lists.

channels.yaml:
    channels:
      - name: tagesschau
        id: UC5NOEUbkLheQcaaRldYW5GA
"""
import argparse
import html
import json
import sys
import urllib.request
import xml.etree.ElementTree as ET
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

TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
  :root {
    --bg: #fafafa; --fg: #1a1a1a; --muted: #6b6b6b; --card: #ffffff;
    --border: #d0d0d0; --accent: #c4302b; --accent-fg: #ffffff;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #121212; --fg: #eeeeee; --muted: #9a9a9a; --card: #1e1e1e;
      --border: #3a3a3a; --accent: #e5483f; --accent-fg: #ffffff;
    }
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; padding: 1rem; background: var(--bg); color: var(--fg);
    font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  }
  h1 { font-size: 1.2rem; margin: 0 0 1rem; }
  .channels { display: flex; flex-wrap: wrap; gap: .5rem; margin-bottom: 1rem; }
  .channels button {
    padding: .55rem 1rem; border-radius: 999px; cursor: pointer;
    border: 1px solid var(--border); background: var(--card); color: var(--fg);
    font-size: .95rem;
  }
  .channels button:hover { border-color: var(--accent); }
  .channels button.active {
    background: var(--accent); color: var(--accent-fg); border-color: var(--accent);
  }
  .player {
    width: 100%; max-width: 1100px; aspect-ratio: 16 / 9; background: #000;
    border-radius: 8px; overflow: hidden; scroll-margin-top: 1rem;
  }
  .player iframe { width: 100%; height: 100%; border: 0; }
  .placeholder { display: grid; place-items: center; height: 100%; color: #888; }
  .note { color: var(--muted); font-size: .9rem; margin: 1rem 0 0; }
  .videos {
    display: grid; gap: .75rem; margin-top: 1rem; max-width: 1100px;
    grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  }
  .video {
    display: flex; flex-direction: column; text-align: left; padding: 0;
    border: 1px solid var(--border); border-radius: 8px; background: var(--card);
    color: var(--fg); cursor: pointer; overflow: hidden; font: inherit;
  }
  .video:hover { border-color: var(--accent); }
  .video.active { border-color: var(--accent); box-shadow: 0 0 0 2px var(--accent); }
  .thumb { position: relative; }
  .thumb img { width: 100%; aspect-ratio: 16 / 9; object-fit: cover; display: block;
               background: #000; }
  .badge {
    position: absolute; right: 6px; bottom: 6px; padding: 1px 5px;
    background: rgba(0, 0, 0, .8); color: #fff; font-size: .75rem; border-radius: 4px;
  }
  .video .meta { padding: .5rem .6rem .6rem; }
  .video .title {
    font-size: .9rem; line-height: 1.3; display: -webkit-box;
    -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden;
  }
  .video .date { font-size: .78rem; color: var(--muted); margin-top: .3rem; }
  .video .date:empty { display: none; }
  #sentinel { height: 1px; }
</style>
</head>
<body>
<h1>__TITLE__</h1>
<div class="channels" id="channels"></div>
<div class="player" id="player">
  <div class="placeholder">Select a channel</div>
</div>
<p class="note" id="note" hidden></p>
<div class="videos" id="videos"></div>
<div id="sentinel" hidden></div>

<script>
const CHANNELS = __CHANNELS_JSON__;
const PAGE_SIZE = 18;   // cards added per "load more"

const channelsEl = document.getElementById("channels");
const playerEl = document.getElementById("player");
const videosEl = document.getElementById("videos");
const noteEl = document.getElementById("note");
const sentinel = document.getElementById("sentinel");

// No autoplay: the video is opened, the user presses play.
const PARAMS = "rel=0&modestbranding=1&iv_load_policy=3";
const state = { ch: -1, shown: 0, current: null };

function loadPlayer(src, title) {
  playerEl.innerHTML = "";
  const iframe = document.createElement("iframe");
  iframe.src = src;
  iframe.title = title;
  iframe.allow = "accelerometer; autoplay; clipboard-write; encrypted-media; " +
                 "gyroscope; picture-in-picture; web-share";
  iframe.allowFullscreen = true;
  iframe.referrerPolicy = "strict-origin-when-cross-origin";
  // Sandbox WITHOUT allow-popups / allow-top-navigation: clicks on the title,
  // the YouTube logo or "Watch on YouTube" do nothing (no new tab, no redirect).
  iframe.setAttribute("sandbox", "allow-scripts allow-same-origin");
  playerEl.appendChild(iframe);
}

function videoSrc(id) {
  return "https://www.youtube-nocookie.com/embed/" + encodeURIComponent(id) +
         "?" + PARAMS;
}

function uploadsSrc(channelId) {
  // Uploads playlist: same ID with UC -> UU (fallback if no list is available).
  return "https://www.youtube-nocookie.com/embed/videoseries?list=" +
         encodeURIComponent("UU" + channelId.slice(2)) + "&" + PARAMS;
}

function formatDate(iso) {
  const d = new Date(iso);
  return isNaN(d) ? "" : d.toLocaleDateString(undefined,
    { year: "numeric", month: "short", day: "numeric" });
}

function formatDuration(sec) {
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = Math.floor(sec % 60);
  const pad = (n) => String(n).padStart(2, "0");
  return h ? h + ":" + pad(m) + ":" + pad(s) : m + ":" + pad(s);
}

function makeCard(v, chIndex) {
  const b = document.createElement("button");
  b.className = "video" + (v.id === state.current ? " active" : "");
  b.dataset.id = v.id;

  const thumb = document.createElement("div");
  thumb.className = "thumb";
  const img = document.createElement("img");
  img.src = "https://i.ytimg.com/vi/" + encodeURIComponent(v.id) + "/mqdefault.jpg";
  img.alt = "";
  img.loading = "lazy";
  thumb.appendChild(img);
  if (v.duration) {
    const badge = document.createElement("span");
    badge.className = "badge";
    badge.textContent = formatDuration(v.duration);
    thumb.appendChild(badge);
  }

  const meta = document.createElement("div");
  meta.className = "meta";
  const title = document.createElement("div");
  title.className = "title";
  title.textContent = v.title;
  const date = document.createElement("div");
  date.className = "date";
  date.textContent = v.published ? formatDate(v.published) : "";
  meta.append(title, date);

  b.append(thumb, meta);
  b.addEventListener("click", () => {
    selectVideo(chIndex, v.id);
    playerEl.scrollIntoView({ behavior: "smooth", block: "start" });
  });
  return b;
}

// Append the next batch of cards for the current channel.
function renderMore() {
  if (state.ch < 0) return;
  const vids = CHANNELS[state.ch].videos;
  const end = Math.min(state.shown + PAGE_SIZE, vids.length);
  for (let i = state.shown; i < end; i++) {
    videosEl.appendChild(makeCard(vids[i], state.ch));
  }
  state.shown = end;
  sentinel.hidden = end >= vids.length;
}

// Keep loading while the sentinel (end of the list) is near the viewport.
function fill() {
  if (state.ch < 0) return;
  const total = CHANNELS[state.ch].videos.length;
  while (state.shown < total &&
         sentinel.getBoundingClientRect().top < window.innerHeight + 400) {
    renderMore();
  }
}

new IntersectionObserver((entries) => {
  if (entries[0].isIntersecting) fill();
}, { rootMargin: "400px" }).observe(sentinel);

function selectVideo(chIndex, videoId) {
  const v = CHANNELS[chIndex].videos.find((x) => x.id === videoId);
  if (!v) return;
  state.current = v.id;
  loadPlayer(videoSrc(v.id), v.title);
  [...videosEl.children].forEach((el) =>
    el.classList.toggle("active", el.dataset.id === v.id));
  history.replaceState(null, "", "#c" + chIndex + "-" + v.id);
}

function selectChannel(chIndex, videoId) {
  const ch = CHANNELS[chIndex];
  state.ch = chIndex;
  state.shown = 0;
  state.current = null;
  videosEl.innerHTML = "";
  [...channelsEl.children].forEach((b, i) =>
    b.classList.toggle("active", i === chIndex));

  if (!ch.videos.length) {
    // No list available at generation time: fall back to the uploads playlist.
    sentinel.hidden = true;
    noteEl.hidden = false;
    noteEl.textContent = "Video list unavailable - showing latest uploads.";
    loadPlayer(uploadsSrc(ch.id), ch.name);
    history.replaceState(null, "", "#c" + chIndex);
    return;
  }
  noteEl.hidden = true;

  const idx = ch.videos.findIndex((v) => v.id === videoId);
  const first = idx >= 0 ? videoId : ch.videos[0].id;
  state.current = first;
  // Make sure the selected video's card exists (it may be deep in the list).
  const needed = idx >= 0 ? idx + 1 : 0;
  renderMore();
  while (state.shown < needed) renderMore();
  fill();
  selectVideo(chIndex, first);
}

CHANNELS.forEach((ch, i) => {
  const b = document.createElement("button");
  b.textContent = ch.name;
  b.addEventListener("click", () => selectChannel(i));
  channelsEl.appendChild(b);
});

// Restore selection from the URL hash: #c<channelIndex>[-<videoId>]
const m = location.hash.match(/^#c(\\d+)(?:-([\\w-]{11}))?$/);
if (m && CHANNELS[+m[1]]) selectChannel(+m[1], m[2]);
</script>
</body>
</html>
"""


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
    p.add_argument("-o", "--output", type=Path, default=Path("index.html"))
    p.add_argument("-t", "--title", default="YouTube Channels")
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

    # JSON goes inside a <script> tag; escape "</" to be safe.
    channels_json = json.dumps(channels, ensure_ascii=False).replace("</", "<\\/")
    out = (TEMPLATE
           .replace("__TITLE__", html.escape(args.title))
           .replace("__CHANNELS_JSON__", channels_json))
    args.output.write_text(out, encoding="utf-8")
    print(f"Wrote {args.output}")


if __name__ == "__main__":
    main()
