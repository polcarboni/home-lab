# ADR 0012: pol-tube list builder and public page

- **Status:** Accepted (live 2026-11-26, checked 2026-11-27). Since 2026-12-01 the
  page is part of the website project ([ADR 0015](0015-website-from-private-repo.md)),
  served at `/projects/youtube-tools/tube/` since 2026-12-13 (`/tube/` redirects).
  This ADR covers the list builder the lab runs.
- **Date:** 2026-11-26

## Context

pol-tube is a page that shows only videos from a fixed list of channels
(`services/tube/channels.yml`): no recommendations, no Shorts, no search
(from a plan, removed 2026-12-14 when done). It works on the laptop (preview at
`127.0.0.1:8081/tube/`). Open questions were: public or only the owner, where it
lives, and how the video list stays fresh.

The owner has chosen (2026-11-26):

- **Public.** The channel list holds no secrets and is already in the public repo.
- **A page first:** `polcarboni.dev/tube/`.
- **Refresh twice a day**, including the tool that lists the videos (`yt-dlp`).

## Decision

```
07:00 / 18:00  tube-build.timer (Pi, user "tube")
                 1. pip install --upgrade yt-dlp     (own venv)
                 2. build_feed.py → /srv/tube/data/videos.json
Visitor ──▶ Cloudflare ──tunnel──▶ nginx 127.0.0.1:8080
                                     /       → /var/www/polcarboni.dev  (website, ADR 0011)
                                     /tube/  → /srv/tube/public         (this ADR)
```

| Part | Choice |
|---|---|
| **Address** | `https://polcarboni.dev/tube/`, same nginx server and Cloudflare Tunnel as the website ([ADR 0011](0011-public-website-cloudflare-tunnel.md)). Nothing new is exposed |
| **Files** | Page in `/srv/tube/public` (from the website repo), data in `/srv/tube/data/videos.json`, generated on the Pi. Both **outside** the website folder, which Ansible overwrites |
| **Static for visitors** | No code runs for visitors on the Pi: nginx serves files only. The list is built in advance by the timer |
| **Video source** | `yt-dlp` lists each channel's uploads (flat mode: id, title, duration; **nothing is downloaded**); the channel's RSS feed adds dates. No Google account, no API key. *2026-12-13:* RSS dates cover only the 15 newest videos, so the others get yt-dlp's **approximate date** (`approximate_date`, from YouTube's "3 weeks ago" text; marked `"approx": true`). A date once saved is kept. Channels with `lang:` are listed a second time in English, the only language yt-dlp reads that text in |
| **Refresh** | systemd timer, **07:00 and 18:00**, small random delay, `Persistent=true` (a missed run catches up) |
| **yt-dlp updates** | **Automatic** with each refresh (`pip install --upgrade` in its own venv). An exception to [ADR 0010](0010-automatic-updates.md) "outside sources by hand": an old `yt-dlp` stops working when YouTube changes, within weeks |
| **On failure** | A channel that fails keeps its last good videos; if all fail, `videos.json` stays unchanged. Exit code 1, so the run shows as failed in `systemctl status` |
| **Runs as** | A system user `tube` without login or sudo; it may write only `/srv/tube/data/` and its venv |
| **Security headers** | nginx `location /tube/` with its own CSP: the site's policy plus `frame-src https://www.youtube-nocookie.com`. All other headers (HSTS, nosniff, Referrer-Policy, Permissions-Policy) **repeated** in that block: in nginx, an `add_header` inside a `location` drops the server's ones |
| **Automation** | Ansible (user, folders, venv, script, timer, nginx location) |

## Consequences

- ✅ No new port, no new tunnel name, no running app: the same exposure as the website.
- ✅ The page keeps working when YouTube blocks the Pi or `yt-dlp` breaks: it shows the last good list.
- ⚠️ **YouTube's terms:** automated listing with `yt-dlp` is against them. YouTube may block the home
  address ("confirm you're not a bot"). Kept small: two runs a day, few channels, two requests per
  channel. If blocked: RSS only (15 newest videos per channel, no durations).
- ⚠️ **Unwatched updates of `yt-dlp`** (from PyPI): a bad release could break the list (the last good
  list stays) or, in the worst case, run harmful code as the `tube` user, which has no other rights.
- ⚠️ **Visitors' browsers contact YouTube/Google** when the page loads the player and thumbnails:
  Google sees their address (the nginx CSP allows only `youtube-nocookie.com` frames).

## Alternatives considered

| Option | Why not |
|---|---|
| Only for the owner (VPN) | No reason to hide it: the list is already public, and the page is part of the portfolio |
| Subdomain `tube.polcarboni.dev` from the start | A tunnel name and nginx server more, for no gain yet |
| RSS feed only | Only the 15 newest videos, no duration (Shorts can't be filtered) |
| YouTube Data API | Needs a Google API key (one more secret) and a daily quota |
| Downloading the videos (`yt-dlp`, Pinchflat) | Redistributing other people's videos in public: not allowed |
| yt-dlp updated by hand (ADR 0010) | The page would go stale every time YouTube changes, until the owner notices |
| Debian's `yt-dlp` package | Too old: it found no videos at all (tested 2026-11-26) |
