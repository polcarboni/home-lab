# Plan: Pi as the lab gateway + video translation web service

_Status: idea / planning (2026-11-18). Nothing here is implemented yet._

This plan collects the networking ideas discussed so far and turns them into an
order of work. The goal is practice that matters for a system-engineer role
(firewalls, DNS, TLS, reverse proxy, access control, monitoring, automation)
and a portfolio piece built around a real service: the Jetson's YouTube
translation program.

---

## 1. The idea in two sentences

The Raspberry Pi becomes the **only entry point** for everyone except me: other
people reach a single HTTPS web app on the Pi (port 443) and nothing else.
That web app shows the lab's status and lets users request translated videos
from the Jetson: a free 30-second preview first, then the full video
(with a login) if they confirm they have the rights.

---

## 2. Current state vs target state

| Connection aspect | Now | Target |
|---|---|---|
| Name lookup | Tailscale MagicDNS resolves machine names (works on any Wi-Fi while the VPN is on) | Same for machines; the Pi adds names for **services** (e.g. `translate.lab`, `status.lab`) |
| Path to an app | Device → directly to the app's port on a machine | Device → Pi `:443` → Pi forwards to the right app/machine |
| Ports used | One port per app | Only `443` for users; app ports hidden behind the Pi |
| Encryption | Tailscale (WireGuard) between devices; apps speak plain HTTP | Tailscale + HTTPS from browser to Pi |
| Who reaches what | Every tailnet device can try every machine and port | Tailscale ACLs: only I reach SSH/everything; others reach only Pi `:443` |
| What each host accepts | To verify (`sudo nft list ruleset`), probably no filtering | Host firewall (nftables): only listed ports, only from allowed sources |
| Health checks | None | Pi probes hosts and services, dashboard + alerts |
| Rebuild a host | Manual | Ansible re-applies firewall, services and config |

---

## 3. Access model (who can connect to what)

| Who | SSH (any host) | Pi `:443` web app | Jetson / laptop directly |
|---|---|---|---|
| **Me (admin)** | ✅ | ✅ incl. admin pages | ✅ |
| **Anyone on the tailnet** (invited) | ❌ | ✅ status page + preview requests (no login) | ❌ |
| **Logged-in user** | ❌ | ✅ + request/download full videos | ❌ |

Internal connections:

| Connection | Allowed |
|---|---|
| Pi → Jetson translation API | ✅ only the Pi |
| Jetson → internet (download source videos) | ✅ outbound only |
| Jetson app ports ← anyone else | ❌ |

> **Updated 2026-11-21:** others are not web-only. The access model is now
> three levels: public / VPN / SSH ([ADR 0006](../adr/0006-access-levels.md)).
> VPN users get the web app above; people who also need a shell get a Linux
> account (ADR 0003 roles), so SSH is ✅ for them.

Two layers enforce every rule: **Tailscale ACLs** (can the packet arrive?) and
the **host firewall** (does this port accept it?). If one is misconfigured, the
other still blocks.

---

## 4. Architecture

```
User's browser ──HTTPS :443 (over Tailscale)──▶ Raspberry Pi ──internal API──▶ Jetson
                                                 - reverse proxy + TLS           - translation program (GPU)
                                                 - web app (UI, login, queue)    - stores full videos
                                                 - DNS for service names         - reports idle/busy, GPU load
                                                 - monitoring + alerts
```

### Components on the Pi
- **Reverse proxy** (Caddy or Traefik): single entry on `:443`, TLS certificates
  (internal CA such as step-ca, or Let's Encrypt via DNS-01 challenge; no open
  ports needed for either).
- **DNS** for service names (e.g. Pi-hole / AdGuard Home / CoreDNS), hooked into
  Tailscale split DNS so names resolve anywhere on the VPN.
- **Web app**: status page, request form, job queue, login, downloads.
- **Monitoring**: Prometheus + Grafana, `blackbox_exporter` (ping/TCP/HTTP/DNS
  probes), `node_exporter` on every host, alerting on failures.

### Components on the Jetson
- The existing translation program (produces the full translated video with
  audio and subtitles, saves it on the Jetson).
- A small **API/worker** wrapped around it, reachable only from the Pi:
  - `status`: idle/busy, GPU load, queue length;
  - `submit job` (preview or full);
  - `job progress`;
  - `fetch result file`.

---

## 5. Translation service: user flow

1. User (on the VPN) opens `https://translate.lab` and sees whether the Jetson is **free or busy**.
2. Pastes a YouTube link → **Preview** (no login needed).
   - The Jetson processes only **30 seconds** (default 0:00–0:30, optionally a chosen start time).
   - If the GPU is busy, the request is **queued**.
3. The page plays the 30 s translated clip.
4. To get the full version the user **logs in**, ticks
   *"I confirm I have the rights to download and translate this video"*, and requests it.
5. The Jetson converts the full video; the page shows **progress** (job ID, periodic polling).
6. When done, a **Download** button appears (optional notification: email/message).

### Making the 30 s preview
- **Cut first (no program change):** download only a time range of the source
  (yt-dlp `--download-sections`), then run the program on that clip.
- Alternative: add start/end options to the program.

### Files

| File | Size | Stored | Delivered |
|---|---|---|---|
| 30 s preview | few MB | copied to the Pi | played in the page |
| Full video | large | stays on the Jetson | downloaded through the Pi, deleted after e.g. 24 h |

### How the download travels
1. Browser clicks Download → request to Pi `:443`.
2. Pi checks login + that the job belongs to this user.
3. Pi requests the file from the Jetson's internal API.
4. Pi **streams** it to the browser as it arrives (no copy saved on the Pi).

The user never connects to the Jetson.

### Can conversion and download overlap?
Not with the program as it is: an MP4 is only complete at the end, and
dubbing/translation needs long audio context. Possible only with chunked output
(HLS / fragmented MP4) and chunked processing, which is a big change for little gain.
→ Progress bar + download when finished.

### Fair-use and safety rules
- One GPU job at a time; queue the rest.
- Max video length; limit previews per device per hour (no login = anyone on the tailnet).
- Limit full jobs per user per day.
- Downloads only for the requesting, logged-in user.
- Auto-delete results (e.g. 24 h) to keep disk usage bounded.
- **Log** who requested which video and when, plus the rights confirmation.
  (The checkbox is a record and a safeguard; it does not by itself make every
  download legal. Keep the service invite-only.)

---

## 6. Performance: does the Pi hop slow downloads?

Barely. The two hops overlap (the Pi streams), so the **slowest link** sets the
speed, and that's normally my home internet **upload**, not the LAN.

Example, 500 MB video:

| Link | Typical speed | Time |
|---|---|---|
| Jetson → Pi (wired LAN) | ~900 Mbit/s | ~5 s |
| Home upload → remote user | ~30 Mbit/s | ~2–3 min |
| **Total** | slowest link | **~2–3 min** (same as without the Pi) |

When the Pi could matter:
- Pi or Jetson on **Wi-Fi** → wire both to the router if possible.
- Many parallel downloads → the Pi encrypts (VPN + TLS); a Pi 5 handles a few hundred Mbit/s.
- Users at home on Wi-Fi → Wi-Fi is the limit.

**Measure, don't guess:** `iperf3` Jetson↔Pi and Pi↔remote laptop; `tailscale
netcheck` / `tailscale ping` (direct vs DERP-relayed). Results go in a portfolio table.

---

## 7. Implementation order

Each step = an ADR (if a decision is involved) + runbook + portfolio write-up
with real command output, managed by Ansible where possible.

### Step 0: Facts to check first
- [ ] Current firewall state on each host: `sudo nft list ruleset` / `sudo iptables -S`.
- [ ] Which ports are listening: `sudo ss -tlnp` on each host.
- [ ] Are the Pi and the Jetson wired or on Wi-Fi?
- [ ] Home upload speed.
- [ ] Can the translation program run on a short clip as-is?
- [ ] Decide the ADR 0003 question (web-only for others?).

### Step 1: Tailscale ACLs
_Postponed on 2026-11-20: Steps 0 and 2 (host firewalls) come first; they don't depend on the ACLs._
_2026-11-21: written as [ADR 0007](../adr/0007-tailscale-access-policy.md) +
[runbook](../runbooks/tailscale-access-policy.md). Changed: `:22` open to every
tailnet user (ease of use); laptop not tagged (it's the owner's device)._

- [x] Tag nodes: `tag:gateway` Pi, `tag:gpu` Jetson (laptop stays the owner's device), 2026-11-21.
- [x] Rules: me → everything; everyone else → Pi `:443` + `:22` (ADR 0007). Pi → Jetson `:8000` (API) + `:9100` (monitoring), opened in advance.
- [x] Add ACL `tests` to the policy so it checks itself (owner test).
- [x] Verify from a non-admin device (2026-11-22, `lab-check` on a member's Windows PC: 13 OK).

### Step 2: Host firewalls (nftables via Ansible)
- [ ] Default-deny inbound; allow established/related; allow `tailscale0` only for listed ports.
- [ ] Pi: 22 (me), 443 (all tailnet), DNS port if used.
- [ ] Jetson: 22 (me), API port only from the Pi.
- [ ] Verify drops with counters and an `nmap` scan from another device.
- [ ] Keep an open SSH session when applying (lockout safety, same as ADR 0002).

### Step 3: DNS for service names
- [ ] Choose a server and the zone name (prefer `.internal`/`.lab`-style over `.local`, which clashes with mDNS).
- [ ] Tailscale split DNS → Pi.
- [ ] Verify with `dig` from home and from another network.

### Step 4: Reverse proxy + TLS on the Pi
- [ ] Caddy/Traefik on `:443`; choose internal CA vs Let's Encrypt DNS-01.
- [ ] Route `status.lab`, `translate.lab`.
- [ ] Verify with `openssl s_client` / `curl -v`.

### Step 5: Monitoring + alerts
_2026-11-21: decided in [ADR 0008](../adr/0008-monitoring-prometheus-grafana.md) (5 phases); [runbook](../runbooks/monitoring.md). Status page for VPN users only, never public._
- [x] node_exporter on Pi + Jetson, Prometheus on the Pi (phase 1, 2026-11-21).
- [ ] Blackbox probes from the Pi (phase 4).
- [ ] Grafana dashboard; alert when the Jetson or the translation API is down.
- [ ] Reuse the data for the status page (VPN users only, never public).

### Step 6: Translation service
- [ ] Jetson API around the existing program (status, submit, progress, fetch).
- [ ] Pi web app: status, preview without login, login for full jobs, queue, rights checkbox, logging.
- [ ] 30 s preview via cut-first approach.
- [ ] Download streaming through the Pi; auto-expiry of results.
- [ ] Rate limits.

### Step 7: Measure and break it
- [ ] `iperf3` / timing table (Section 6).
- [ ] Failure drills: Pi off, Jetson off, GPU busy, disk full. Record what breaks and how it recovers.

---

## 8. Open decisions

| Decision | Options | Notes |
|---|---|---|
| ~~Others' access~~ | Decided 2026-11-21: three levels, SSH only for those with an account | [ADR 0006](../adr/0006-access-levels.md) |
| Reverse proxy | Caddy (simple, auto TLS) / Traefik | |
| Certificates | Internal CA (step-ca) / Let's Encrypt DNS-01 | DNS-01 needs a real domain: being bought (2026-11-21), so DNS-01 is likely |
| DNS server | Pi-hole / AdGuard Home / CoreDNS / Unbound | |
| Login | Built into the app / proxy-level auth (e.g. Authelia) / Tailscale identity headers | |
| Notifications | None / email / chat message | |
| Result retention | e.g. 24 h | Disk on the Jetson |

---

## 9. Public-repo reminder

The repo is public. Before committing anything from these steps, redact: IPs,
tailnet name, real device/user names in ACLs, certificate SANs, logs, pcaps,
and any user/video identifiers from the request log.
