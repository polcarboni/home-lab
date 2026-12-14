# pol-tube

A page that shows only videos from the channels in [`channels.yml`](channels.yml):
no recommendations, no Shorts, no search. Live at `https://polcarboni.dev/projects/youtube-tools/tube/` (the old `/tube/` redirects)
([ADR 0012](../../docs/adr/0012-public-tube-page.md)).

| File | What |
|---|---|
| `channels.yml` | The channel list (public). Add a channel: name + its `UC…` id, optionally `lang:` (e.g. `it`) so titles come in that language instead of English, and `scan: N` to keep only the N newest videos |
| `build_feed.py` | Lists each channel's uploads with `yt-dlp` (nothing downloaded), drops videos under 5 min, writes `videos.json`. Every video has a date: exact from the RSS feed (15 newest), otherwise approximate from yt-dlp (`"approx": true`; the older the video, the rougher). A channel with `lang:` is listed twice (titles in its language, dates in English). Reads a channel's full list once, then only the 200 newest each run, merged with the saved ones (`--full`: read all again). A failed channel keeps its last good videos |
| Page | `index.html`, `tube.css`, `tube.js` (reads `videos.json`): in the private **website repo**, `tools/tube/` (an external project, see the main README). Uses the website's stylesheet and theme scripts |
| `requirements.txt` | Python packages for the laptop (pinned `yt-dlp`) |

## On the laptop

```bash
cd services/tube
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # once
.venv/bin/python build_feed.py channels.yml -o ~/website/tools/tube/videos.json   # list for the preview (gitignored there)
~/website/scripts/website-preview.sh             # the website's preview
```

The page's files are changed in the website repo (raise `?v=N` in its `index.html` after a CSS/JS change).

## On the Pi

Installed by the third play of [`ansible/website.yml`](../../ansible/website.yml)
(`--tags tube` for this part only):

| Where | What |
|---|---|
| `/srv/tube/public/` | The page (root-owned), served by nginx at `/projects/youtube-tools/tube/` |
| `/srv/tube/data/videos.json` | The list, served at `/projects/youtube-tools/tube/videos.json` |
| `/srv/tube/venv/` | `yt-dlp` + PyYAML |
| `tube-build.timer` | 07:00 and 18:00: update `yt-dlp`, then rebuild the list, as user `tube` |

```bash
systemctl list-timers tube-build        # next run
sudo journalctl -u tube-build -n 30     # last runs
sudo systemctl start tube-build         # refresh now
```
