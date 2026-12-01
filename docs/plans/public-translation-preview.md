# Plan: public "translate a YouTube video" preview on the website

_Status: idea / planning (2026-11-26). Nothing here is implemented yet._
_Related: [Pi gateway + translation service](pi-gateway-and-translation-service.md)
(the VPN-only version), [ADR 0011](../adr/0011-public-website-cloudflare-tunnel.md)
(public website), [ADR 0006](../adr/0006-access-levels.md) (access levels)._

---

## 1. The idea in two sentences

A page on `polcarboni.dev` where a visitor pastes a YouTube link and gets back a
**30-second translated preview**, made by the Jetson. It's the first
**interactive** part of the website, and a public demo of the translation project.

### What changes compared to the existing plan

| | Existing plan (VPN-only) | This plan (public) |
|---|---|---|
| Who can use it | People on the tailnet | **Anyone on the internet** |
| Address | `translate.lab` (VPN) | `polcarboni.dev/translate/` |
| What you get | Preview, then the full video after login | **Preview only** (the full video stays VPN-only, later) |
| Main risk | Low: known people | **Strangers using the GPU, abuse, copyright** |

---

## 1b. The translation program today (from its README, 2026-11-26)

Lives on the Jetson in `~/youtube-translator` (separate project, not in this repo).

| Fact | Value | What it means for this plan |
|---|---|---|
| How it runs | Docker image `youtube-translator`, started with `docker compose run --rm translator "<YouTube URL>" --target <lang>` | The Jetson API (Step 2) starts this container, or the API goes **inside** the same image |
| Input | A **YouTube link** (it downloads the video itself with yt-dlp) | The 30 s cut must happen **inside the program**: add a start/length option that uses yt-dlp `--download-sections` |
| Target language | `--target de` (any code) | The language could be a choice on the page (D2) |
| Models | Speech recognition with Whisper (medium) + CTranslate2 on the GPU (CUDA, float16/int8) | Loading the models takes time: a container that **stays running** with the models loaded is faster than a new container per job |
| Model downloads | From Hugging Face (optional token for speed) | The token is a **secret**: on the Jetson only, never committed |
| Host setup | `"default-runtime": "nvidia"` in `/etc/docker/daemon.json`; image built from source (heavy, needs swap) | Not in Ansible yet: add it, so a rebuilt Jetson can run it again |
| **Status** | **End to end doesn't work yet**; Whisper medium end to end not tested | **Step 1 is making it work at all**, before any API or web page |

Still unknown (Step 0): what the **output** is (subtitles file? video with
subtitles? dubbed voice?), how long a 30 s clip takes, how much GPU memory it
uses, and whether the source language is detected automatically.

---

## 2. Decide first (these shape everything else)

| # | Question | Options | My suggestion |
|---|---|---|---|
| D1 | **Which videos?** | a) any YouTube link · b) only channels/videos I allow · c) a fixed list of ready-made demos | **Start with b)**: strangers can't make my server download anything they want; widen later if it goes well |
| D2 | **Languages** | fixed (e.g. EN → IT) · visitor chooses | Fixed at first: one less thing to validate and test |
| D3 | **Output** | dubbed audio · subtitles · both | Whatever the program already does best |
| D4 | **Bot protection** | Cloudflare Turnstile (free, no puzzles for most people) · none | **Turnstile**: one GPU job is expensive, a bot can ask for thousands |
| D5 | **Where the "brain" (API) runs** | on the Pi · on the Jetson directly | **Pi**: the Jetson stays private (only the Pi reaches it, as today) |
| D6 | **How long results are kept** | e.g. 24 h · 7 days | 24 h, and the same video asked twice returns the saved copy |

> ⚖️ **Copyright and YouTube's terms.** Downloading and republishing parts of other
> people's videos isn't automatically allowed, even 30 seconds. D1 b) or c) keeps
> it to videos I'm allowed to use (mine, Creative Commons, or with permission).
> Write the chosen rule on the page.

---

## 3. How it works

```
Visitor's browser
   │ 1. pastes link, clicks "Translate"
   ▼
Cloudflare (HTTPS, Turnstile, rate limits)
   │ tunnel (outgoing from the Pi, as today)
   ▼
Raspberry Pi
   ├─ nginx :8080 (loopback)
   │    ├─ /            → static website (as today)
   │    └─ /api/        → small API app (new, loopback only)
   └─ API app: checks the link, queues the job, keeps the results
           │ 2. "make a 30 s preview of video X" (Tailscale, Pi → Jetson :8000, already allowed)
           ▼
       Jetson
           ├─ translation API :8000 (new): one job at a time
           ├─ yt-dlp downloads ONLY 30 s (--download-sections)
           └─ translation program → preview.mp4 → sent back to the Pi
```

### What the visitor sees

| Step | Screen |
|---|---|
| 1 | Text box + "Translate" button (+ Turnstile check) |
| 2 | "Queued (position 2)" or "Translating… about 2 min" |
| 3 | The 30 s translated clip plays in the page, with a link to the original video |
| Busy / error | Plain message: "The GPU is busy, try in a few minutes" / "This link isn't allowed" |

Translation takes time, so the page doesn't wait on one long request:
1. `POST /api/translate` → answers at once with a **job number**.
2. The page asks `GET /api/jobs/<number>` every few seconds.
3. When it's done, the answer contains the clip's address, and the page plays it.

---

## 4. Protection (the important part of going public)

| Layer | What it stops | How |
|---|---|---|
| **Link check** | Strange input, "download this other website" | Take only the 11-character video ID from the link and rebuild the URL myself. The visitor's text never reaches a shell command |
| **Allowed list** (D1) | Unwanted videos | Channel/video ID must be on my list |
| **Length check** | Huge downloads | Ask yt-dlp for the video's info first; download only 30 s |
| **Turnstile** (D4) | Bots | Token checked by the API before any work starts |
| **Rate limits** | One person filling the queue | Cloudflare rule + nginx `limit_req` + per visitor in the API (`CF-Connecting-IP`), e.g. 3 previews/hour |
| **Queue cap** | Endless waiting | One GPU job at a time, max ~5 waiting; more → "busy, try later" |
| **Cache** | Repeat work | Same video → same saved clip, no new GPU job |
| **Auto-delete** | Full disk | Clips older than 24 h deleted (systemd timer) |
| **Kill switch** | Something going wrong | One setting turns the form off ("Paused") without a deploy |
| **Isolation** | A bug in the API becoming a bigger problem | API as its own unprivileged user, listening on loopback only, systemd sandbox options; Jetson reachable only from the Pi (already true) |
| **Logs** | Not knowing what happened | Log time, video ID, result, how long. **Never commit** visitor IPs (redaction policy) |

---

## 5. Order of work

Small steps, each tested before the next; ADR + runbook + portfolio write-up as usual.

### Step 0: Facts to check
- [x] Input and how it runs: YouTube link → Docker container (section 1b).
- [ ] What is the **output** (file names, formats: subtitles, video, dubbed audio)?
- [ ] Is the source language detected automatically?
- [ ] The Jetson is on **Wi-Fi** (no cable): fine for 30 s clips, but note it.
- [ ] Decisions D1–D6 above.

### Step 1: Make the program work end to end (Jetson, by hand)
- [ ] Get `docker compose run --rm translator "<URL>" --target de` working on one short video (README: "does not work yet").
- [ ] Add a **start / length option** (e.g. `--start 0 --duration 30`) that downloads only that part (yt-dlp `--download-sections "*0:00-0:30"`).
- [ ] Time it on a 30 s clip, first run (models downloading) vs second run (models cached). This sets the page design: wait in the page vs "come back later".
- [ ] Note GPU memory while it runs (`tegrastats` or `jtop`): can anything else run at the same time?
- [ ] Write the steps in a runbook; Docker `default-runtime` setting into Ansible.

### Step 2: Jetson translation API (VPN-only)
> **Replaced by [ADR 0013](../adr/0013-translator-api.md) (2026-11-27):** separate
> `translator-api` service in home-lab, CLI as a subprocess per job (models load
> per job), YouTube video ID only. The list below is the earlier idea.

- [ ] Small API on `:8000` (FastAPI) **inside the translator image**, so the models stay loaded between jobs: `submit`, `status`, `result`.
- [ ] Runs as a long-lived container (`docker compose up -d`, `restart: unless-stopped`), not one container per job.
- [ ] One job at a time; refuses work when busy.
- [ ] The URL is passed as a list of arguments, never through a shell.
- [ ] Test from the Pi with `curl` (positive), and from the laptop (must be refused: policy allows only the Pi).

### Step 3: Pi API app (still not public)
- [ ] Link check, allowed list, queue, cache, auto-delete.
- [ ] Runs as its own user on `127.0.0.1`, managed by Ansible (like `website.yml`).
- [ ] nginx: `/api/` → the app. Test with `curl` on the Pi.

### Step 4a: Frontend first, with a fake backend (next, chosen 2026-11-26)
Build the page before the Jetson part works, to see and test the flow.
- [ ] `site/translate/index.html` + `js/translate.js`: link box, "Translate" button, status text, video player.
- [ ] A **fake API** in the JavaScript (or static JSON files) that answers like the real one will:
      "queued" → "working" → "done" with a sample clip. Swapping it for the real `/api/` later changes only the URLs.
- [ ] Link check in the page (extract the 11-character ID, show an error otherwise). The server checks again later: the page check is only for comfort.
- [ ] Same look as the site (light/dark, phone); respects the site's CSP (scripts only from the site itself).
- [ ] Preview locally (website repo: `scripts/website-preview.sh`), not deployed, or deployed but not in the menu and clearly marked "demo".
- [ ] Write down the **API contract** (requests and answers) as it comes out of this step: it's what the Pi app and the Jetson must follow.

### Step 4: The web page (connected to the real API)
- [ ] `site/translate/index.html` + `js/translate.js`: form, progress, video player.
- [ ] Same look as the rest of the site (light/dark, phone layout).
- [ ] Test through the VPN first (or with the form hidden from the menu).

### Step 5: Protection
- [ ] Turnstile, rate limits (Cloudflare + nginx + app), queue cap, kill switch.
- [ ] Negative tests: bad link, not-allowed video, 4th request in an hour, full queue, Jetson off.

### Step 6: Go public
- [ ] **ADR 0012**: first dynamic, public part of the site (what's exposed, the limits, the risks).
- [ ] Add the page to the menu.
- [ ] Watch logs and Grafana for the first days (GPU load, queue, errors).

### Step 7: Portfolio
- [ ] Write-up: architecture diagram, timings, the protection table, a failure drill (Jetson off during a job).

---

## 6. Technology choices (suggestions, open)

| Part | Suggestion | Why |
|---|---|---|
| Pi API app | Python + FastAPI (or Flask) | Small, easy to read, good for JSON APIs |
| Queue + job state | SQLite | One file, survives a restart, no extra service |
| Jetson API | Python + FastAPI | Same language as the Pi app and yt-dlp |
| Page | Plain HTML + JavaScript (`fetch`) | Same as the rest of the site, no build step |
| Bot check | Cloudflare Turnstile | Already using Cloudflare, free |

---

## 7. Open questions

- Should the preview start at 0:00 or let the visitor choose a start time?
- Show a "GPU free / busy" badge on the page (from the monitoring data)?
- Later: link to the full-video service for VPN users?

## 8b. Two repos: translator vs home-lab (open, 2026-11-26)

The translation program will be its **own public GitHub repo**. Suggested split:

| Goes in the **translator repo** | Goes in **home-lab** (this repo) |
|---|---|
| The program, Dockerfile, its README | How it's **deployed** on the Jetson (Ansible: clone/build a **pinned version**, Docker runtime setting, start the service) |
| The Jetson HTTP API (Step 2), generic: works on any Jetson, no lab names or addresses | The Pi API app, nginx `/api/`, limits, Turnstile (the public-facing part) |
| Its own tests and releases (tags like `v0.1.0`) | ADRs, runbooks, portfolio write-up, the `/translate/` web page |
| API description (what `submit` / `status` / `result` take and return) | Links to the translator repo and the version in use |

- **The API is the contract** between the two: change it only with a new version.
- home-lab always runs a **chosen version** (a tag), never "whatever is latest": rebuilds give the same result, and updating is a deliberate step with a rollback (previous tag).
- Same rules in the new repo: gitleaks pre-commit hook, no tokens (Hugging Face), no lab IPs or tailnet names.
- Open: does the Jetson API live in the translator repo (suggested: it's useful to anyone running it) or in home-lab?

## 8. Public-repo reminder

Never commit: visitor IPs, request logs, the Turnstile secret key, the tunnel
token, the Hugging Face token, real video IDs from visitors' requests.
