# ADR 0014: Public translate backend

- **Status:** Accepted (2026-11-30). 🟡 Public and linked from the website (no
  users yet, 2026-12-13); the safeguards planned for that point are not built
  (see Risks). The page is part of the website project, at
  `/projects/youtube-tools/translator/` since 2026-12-13; the API stays at
  `/translate/api/`.
- **Date:** 2026-11-30

## Context

The translate page works end to end, tested from the laptop preview through an
SSH tunnel: paste a YouTube link, the first 30 s are dubbed on the Jetson
([ADR 0013](0013-translator-api.md)). Its backend runs on the Pi and is
the **only** caller of the Jetson (decision D7: the waiting line is on the Pi).

The owner has chosen (2026-11-30):

- **Public, no login**, to start testing from anywhere. Testing will be limited;
  the page is not advertised.
- **Off switch:** stop the backend (`translate_enabled=false`, runbook): then
  no code runs for visitors and the page says "not reachable". Turning off the
  Jetson alone stops translations, but the backend still answers.

## Decision

```
Visitor ──▶ Cloudflare ──tunnel──▶ nginx 127.0.0.1:8080 (Pi)
                                     /translate/      → the page (static files)
                                     /translate/api/  → translate-web 127.0.0.1:8095 (Pi)
                                                          │ key, one job at a time
                                                          ▼
                                                   Jetson API (Tailscale :8000)
```

| Part | Choice |
|---|---|
| **Address** | `https://polcarboni.dev/translate/`, same nginx server and Cloudflare Tunnel as the website ([ADR 0011](0011-public-website-cloudflare-tunnel.md)) and pol-tube ([ADR 0012](0012-public-tube-page.md)). Nothing new is exposed |
| **Page** | Static files, deployed **outside** the website folder (since 2026-12-01 from the website repo, [ADR 0015](0015-website-from-private-repo.md)) |
| **Backend** | `services/translate-web/` as a systemd service on `127.0.0.1:8095`, system user `translate-web` (no login, no sudo) in group `translator-client`: it reads `/etc/translator-api/key`, nobody else does |
| **Results** | `/var/lib/translate-web/` (`0700`); a video is deleted after 30 min, on the visitor's next request, or when the service restarts (D6) |
| **Waiting line** | In memory for the first tests (a restart loses waiting jobs); **SQLite** before the page is advertised. 📝 *Still in memory (2026-12-13)* |
| **Limits** | One active job per visitor (random cookie), 15 waiting, 30 s per video, 5 min per job on the Jetson; nginx limits **per visitor IP** (from Cloudflare's `CF-Connecting-IP`): 6 new jobs and 30 title lookups a minute. The lookup limit protects the Pi's address at YouTube (pol-tube uses it too) |
| **What visitors see** | Short error messages only; never the Jetson's answers, the key or its address |
| **Deploy** | Ansible, like the other services; the nginx config gets two `location` blocks |

## Risks accepted for the test phase

🟡 *2026-12-13: the page is public and linked from the website, with no users yet.
The measures in the last column are 📝 to do.*

| Risk | Why acceptable now | Before advertising the page |
|---|---|---|
| Other people's videos are downloaded, dubbed and offered for download | Only the first 30 s, only for testing, not advertised, results deleted after 30 min | Rights notice and checkbox, request log, maybe an allowed-channels list |
| Anyone can keep the GPU busy | Low traffic expected; per-IP limit; one job per visitor; Jetson off = everything off | Turnstile (bot check) or Cloudflare Access (login by email) |
| Video traffic through Cloudflare and the home upload | Short clips (a few MB) | Watch usage; size limits |
| Code running for visitors on the Pi | Unprivileged, hardened service; inputs checked; off when not testing | Plan for updating the pinned Python packages |

## Alternatives considered

| Option | Why not now |
|---|---|
| Cloudflare Access (email login in front of `/translate/`) | Owner wants open testing; stays the first option if abuse appears |
| VPN only (Tailscale, like the live view) | Every tester would need Tailscale |
| Page on the laptop + SSH tunnel (as tested) | Only works for the owner, on the laptop |

## Consequences

- One more public path on the Pi, with code running for visitors (the first
  one: the website and pol-tube are static).
- The tunnel and the laptop preview are no longer needed to use the page.
- `docs/plans/pi-gateway-and-translation-service.md`: the "Pi web app" part is
  replaced by this ADR (VPN + login in the plan → public for testing here).
