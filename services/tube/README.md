# pol-tube

A page that shows only videos from the channels in [`channels.yml`](channels.yml):
no recommendations, no Shorts, no search. Live at `https://polcarboni.dev/tube/`
([ADR 0012](../../docs/adr/0012-public-tube-page.md)).

| File | What |
|---|---|
| `channels.yml` | The channel list (public). Add a channel: name + its `UC…` id, optionally `lang:` (e.g. `it`) so titles come in that language instead of English, and `scan: N` to keep only the N newest videos |
| `build_feed.py` | Lists each channel's uploads with `yt-dlp` (nothing downloaded), drops videos under 5 min, writes `videos.json`. Reads a channel's full list once, then only the 200 newest each run, merged with the saved ones (`--full`: read all again). A failed channel keeps its last good videos |
| `web/` | The page: `index.html`, `tube.css`, `tube.js` (reads `videos.json`). Uses the website's stylesheet and theme scripts |
| `requirements.txt` | Python packages for the laptop (pinned `yt-dlp`) |

## On the laptop

```bash
cd services/tube
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # once
.venv/bin/python build_feed.py channels.yml      # writes web/videos.json (gitignored)
../../scripts/website-preview.sh                 # http://127.0.0.1:8081/tube/
```

After a change to `tube.css` or `tube.js`, raise its `?v=N` in `web/index.html`.

## On the Pi

Installed by the third play of [`ansible/website.yml`](../../ansible/website.yml)
(`--tags tube` for this part only):

| Where | What |
|---|---|
| `/srv/tube/public/` | The page (root-owned), served by nginx at `/tube/` |
| `/srv/tube/data/videos.json` | The list, served at `/tube/videos.json` |
| `/srv/tube/venv/` | `yt-dlp` + PyYAML |
| `tube-build.timer` | 07:00 and 18:00: update `yt-dlp`, then rebuild the list, as user `tube` |

```bash
systemctl list-timers tube-build        # next run
sudo journalctl -u tube-build -n 30     # last runs
sudo systemctl start tube-build         # refresh now
```
