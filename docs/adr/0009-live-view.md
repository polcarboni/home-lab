# ADR 0009: Live view: on-demand live usage of the lab machines

- **Status:** Accepted (terminal view 2026-11-22, web page 2026-12-02)
- **Date:** 2026-11-21

## Context

Grafana (ADR 0008) shows history, 30–60 s behind. The owner wants a **live**
page (about 1 s) with the usage of each lab machine: CPU, memory, disk,
temperature and, on the Jetson, GPU and power (from `jtop`).

Requirements (owner, 2026-11-21):

- **Nothing runs while nobody watches.** It starts when someone opens the page.
- A viewer sees **only the machines they have access to**, mirroring the
  current access rules: owner = all, VPN users = the Pi and the Jetson.
- **Owner only for now.** Later VPN users open it on the Pi's `https://` `443`.
  (Changed 2026-11-23: VPN users open it on `8090` already; see "Ports".)
  **Never reachable from outside the VPN** (ADR 0006).

Facts: the Jetson has the `jtop` Python library (4.3.2) and the `jtop` service;
both nodes have `psutil`; Debian on the Pi has `aiohttp`; `tailscale whois`
works without root on the Pi and returns the viewer's login, device and app
capabilities.

## Decision

```
Browser ──▶ Pi: web app ── tailscale whois ──▶ which machines may this viewer see?
                 │
                 ├──▶ Pi:     agent (localhost) ─┐
                 └──▶ Jetson: agent (+ jtop)  ───┴─▶ one line of numbers per second ──▶ browser
```

| Part | Where | Starts | Stops |
|---|---|---|---|
| **Web app** (`lab-live`) | Pi | systemd socket activation: on the first request | By itself, 60 s after the last viewer left |
| **Agent** (`lab-live-agent`) | Each lab machine | systemd socket activation, one process per connection from the web app | When the web app disconnects |

- **Agent:** a small Python program. It writes one line of JSON per second
  (CPU %, memory %, disk %, temperatures; Jetson also GPU %, GPU temperature,
  power) for as long as the connection is open. No web server, no login: it
  only talks to the web app. Runs as a throw-away system user
  (`DynamicUser`), on the Jetson with the `jtop` group to read jtop.
  *(2026-12-02: now a fixed system user `lab-live`, see
  [ADR 0017](0017-live-view-agent-fixed-user.md).)*
- **Web app (backend):** Python with `aiohttp` (Debian package). Serves the
  page; pushes the numbers to the browser with Server-Sent Events. It keeps
  **one** connection per machine, shared by all viewers, and only while there
  are viewers.
- **Page (frontend): TypeScript** (owner's choice, 2026-11-21). Compiled to
  plain JavaScript **on the laptop** (the Ansible control node) when
  deploying; the Pi only serves the finished static files and needs no
  Node.js. Built files are not committed.
- **Access from the Tailscale policy:** the web app asks `tailscale whois`
  who the viewer is and reads an **app capability** from the policy (a grant
  with `"app"`). No user list of its own. Example:

  ```jsonc
  {"src": ["group:admins"],     "dst": ["tag:gateway"], "app": {"<cap>/live-view": [{"devices": ["*"]}]}},
  {"src": ["autogroup:member"], "dst": ["tag:gateway"], "app": {"<cap>/live-view": [{"devices": ["raspberrypi", "nvidia-jetson-orin-nx"]}]}},
  ```

  A viewer without the capability sees nothing.
  *Since ADR 0019: one capability `polcarboni.dev/cap/lab` with the roles
  `admin` and `view`; no role = 403.*
- **Ports:** web app on the Pi `8090`, `tailscale0` only. Since 2026-11-23
  **every VPN user** may reach it (policy grant `autogroup:member` →
  `tag:gateway:8090`; was admin only). Traffic inside the tailnet is already
  encrypted (WireGuard), so HTTPS isn't needed for privacy; later the page
  moves behind HTTPS on `443` with the other web services, and `8090` is
  removed from the grant. *Done 2026-12-02: the page is behind HTTPS on `443`
  (lab site, [ADR 0016](0016-vpn-only-lab-site.md)); `8090` listens on
  `127.0.0.1` only and is no longer in the policy.* Agent `9101`: on the Pi localhost only; on the other servers
  (the Jetson, later more) `tailscale0` only, and the policy lets only the
  Pi (and the admin, who reaches every port on tagged servers) reach it
  (`tag:gateway` → `autogroup:tagged`, so new tagged servers need no policy
  change; plan, "Deploy and update").
- **Code** in `services/live-view/` (`agent/`, `app/`, `web/` for the
  TypeScript page), installed with Ansible
  (`ansible/live-view.yml`); agent addresses looked up at deploy time
  (`tailscale ip -4`), like Prometheus. *Since 2026-12-14 the page code is in
  the website's private repository (`tools/lab/`), fetched and built by
  `live-view.yml`; the agent and web app stay here.*

## Alternatives considered

| Option | Why not |
|---|---|
| ttyd showing `jtop` in the browser | Quick, but one machine only, terminal look, and a terminal in a browser is more to secure |
| Grafana with a 1 s collection | Collects all the time, also when nobody watches; 1 s data on the SD card |
| Agents that run all the time | Breaks "nothing runs when nobody watches" |
| Browser connects to each machine directly | Breaks "the Pi is the only door" (ADR 0006); every machine would need a web port for visitors |
| Own user list in the web app | A second place for access rules; the Tailscale policy already knows who is who |
| FastAPI / pip packages | More dependencies, updates outside `apt`; `aiohttp` from Debian is enough |
| Plain JavaScript page | Simpler (no build step), but the owner wants TypeScript: type checks and practice |
| Building the page on the Pi | Needs Node.js on the always-on gateway; building on the laptop keeps the Pi small |

## Consequences

**Positive**

- Zero cost when unused: no process waits, nothing polls.
- Access is decided in one place (the Tailscale policy) and mirrors it.
- The same agent and page can later show "Jetson: translating / free" for the
  translation app.

**Negative / accepted**

- A first visit takes 1–2 s longer (systemd starts the app, the app the agents).
- New code to maintain (agent + web app + page), and a build step for the
  TypeScript page (Node.js on the laptop only).
- One more port (`9101`) in the policy and on the Jetson's firewall.
- ✅ *Done (e5):* access comes from the policy.
  Until e5 (access from the policy) is done, every viewer sees every card
  (today the Pi and the Jetson, which VPN users may see anyway). A machine
  only the owner should see must wait for e5.
