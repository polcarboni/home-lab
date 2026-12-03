# Plan: live view (ADR 0009)

_Status: in progress since 2026-11-22. Terminal view installed with Ansible (steps a–d ✅); web page on `http://raspberrypi:8090`, on demand, with cards per server (e1–e4, e2a–e2b ✅); next: e2c, active users (design below). Branch `feat/live-view-users`._

Design and reasons: [ADR 0009](../adr/0009-live-view.md). In short: a page on
the Pi that shows live usage (about every second) of the lab machines the
viewer may see; nothing runs while nobody watches.

## Decided

| Topic | Decision |
|---|---|
| Who sees it now | Owner only (Pi `8090`, Tailscale, admin by policy) |
| Later | VPN users on the Pi's `https://` `443`; **never** from outside the VPN |
| What each viewer sees | Mirrors the current access: owner all machines, VPN users Pi + Jetson. Read from the Tailscale policy (app capability), no own user list |
| Backend | Python + `aiohttp` (Debian package), on the Pi |
| Agents | Python + `psutil` (+ `jtop` on the Jetson), one process per connection (systemd socket activation) |
| Frontend | **TypeScript**, built on the laptop, served as static files by the Pi |
| Code | `services/live-view/agent/`, `app/`, `web/` |
| Deploy | `ansible/live-view.yml` |

## Steps

| # | Step | Done when |
|---|---|---|
| 0 | **Tooling on the laptop**: Node.js + TypeScript (+ a bundler, e.g. esbuild). Decide: Ubuntu packages (`nodejs` 18, `node-typescript` 4.8: old) or Node LTS + `npm` (TypeScript 5) | `tsc --version` works; a hello-world `.ts` compiles |
| 1 | **Agent**: reads CPU %, memory %, disk %, temperatures; Jetson also GPU %, GPU temperature, power (jtop). Prints one JSON line per second | Run by hand on the Jetson and the Pi: numbers every second, `Ctrl+C` stops it |
| 2 | **Agent as socket-activated service** (`lab-live-agent.socket` + `@.service`, `DynamicUser`, `jtop` group on the Jetson), port `9101`: Pi localhost only; Jetson `tailscale0`. **Tailscale policy:** `tag:gateway` → `tag:gpu` `tcp:9101`; **Jetson firewall:** `9101` on `tailscale0` | From the Pi: `nc <jetson> 9101` prints lines; after closing, **no agent process left** (`systemctl list-units 'lab-live-agent@*'` empty) |
| 3 | **Backend + page**: `aiohttp` app on the Pi (socket-activated on `8090`, exits 60 s after the last viewer), Server-Sent Events; TypeScript page with one card per machine | `http://<Pi>:8090` on the laptop shows live cards for Pi + Jetson |
| 4 | **Access from the policy**: app capability in a grant (`"app"`), read via `tailscale whois`; the capability's name format to be tested in the policy editor | Owner sees all; a viewer without the capability sees nothing (test) |
| 5 | **Ansible** (`live-view.yml`: agents, app, build the page on the laptop, copy; Pi firewall `8090` on `tailscale0`), runbook, ADR 0009 → Accepted, README | Dry run, apply, second run `changed=0`; "nothing running when idle" check |
| later | Behind HTTPS on `443` for VPN users (with ADR 0008 phase 3, after the domain) | A member opens it over the VPN; from outside: nothing |

## Progress (WIP, 2026-11-22)

A terminal-only prototype works (no web page yet), code in `services/live-view/`:

| File | What it does |
|---|---|
| `agent/agent.py` | Prints CPU, memory, disk, hottest temperature as one JSON line per second |
| `agent/lab-live-agent.socket` + `@.service` | systemd starts one agent per connection (`DynamicUser`); **temporary port `8000`** (already open Pi → Jetson) |
| `app/lab_live.py` | On the Pi: connects to the Jetson agent, adds the Pi's own numbers, prints both. One command: `python3 ~/lab_live.py` |

Installed **by hand** for testing: Jetson `/opt/lab-live/agent.py` and the two units
in `/etc/systemd/system/` (socket enabled); Pi `~/agent.py` + `~/lab_live.py`.
Rollback on the Jetson: `systemctl disable --now lab-live-agent.socket`, remove the
two units and `/opt/lab-live`, `daemon-reload`.

Weak spots of the prototype, fixed by the architecture below: no GPU values; the
viewer knows one Jetson only and crashes if it is off or a field is missing;
installed by hand; port `8000` belongs to the translation API.

## Architecture (agreed 2026-11-22)

```
            Pi (central, always on)                          Jetson
┌──────────────────────────────────────────┐        ┌─────────────────────────┐
│  lab-live   (one command)                │        │                         │
│    └─ agents.py: one reader per machine ─┼─9101──▶│ socket → agent.py       │
│         (reconnects, marks "offline")    │        │   base + jtop collector │
│    └─────────────────── localhost:9101 ──┼──▶ socket → agent.py (base only)
│  /etc/lab-live/agents.json  ◀── Ansible (from the inventory)
└──────────────────────────────────────────┘
later: web.py uses the same agents.py → browser
```

The Pi runs its own agent on localhost, so the viewer treats every machine the same.

| Part | Where | Job |
|---|---|---|
| `agent/agent.py` | Every machine | Runs a list of **collectors**, sends one JSON line per second. A collector that fails only leaves its fields out |
| Collector `base` | Every machine | CPU, memory, disk, temperature (psutil) |
| Collector `jetson` | Where `jtop` imports | GPU %, GPU temperature, power |
| `app/agents.py` | Pi | One `asyncio` task per machine: connect, reconnect every 5 s, keep the latest values |
| `app/cli.py` → `lab-live` | Pi | Prints all machines on its own 1 s clock; `offline` for unreachable ones |
| `app/web.py` (later) | Pi | Same `agents.py` (aiohttp is asyncio too), Server-Sent Events to the page |
| `ansible/live-view.yml` | Laptop | Installs agents (templated units), viewer, `agents.json`, `/usr/local/bin/lab-live` |

**Message format** (one flat JSON object per line, unit in the name, all fields
optional except `v` and `host`; the viewer prints `—` for missing ones):

```json
{"v": 1, "host": "nvidia-jetson-orin-nx", "time": 1795000000,
 "cpu_pct": 4.1, "mem_pct": 12.9, "disk_pct": 40.3, "temp_c": 44.1,
 "gpu_pct": 0.0, "gpu_temp_c": 42.5, "power_w": 5.1}
```

**Config** on the Pi, written by Ansible (Jetson address from `tailscale ip -4`);
`--agent NAME=HOST:PORT` overrides it for tests:

```json
{"agents": [
  {"name": "raspberrypi",           "address": "127.0.0.1:9101"},
  {"name": "nvidia-jetson-orin-nx", "address": "100.64.0.x:9101"}
]}
```

**Network:** Pi agent on `127.0.0.1:9101`; Jetson agent on `9101`, firewall
`tailscale0` only, policy only `tag:gateway` → `tag:gpu:9101` (the laptop can no
longer reach it directly). Port `8000` goes back to the translation API.

**Service unit:** `DynamicUser`, `SupplementaryGroups=jtop` (Jetson only, via the
template), `NoNewPrivileges`, `ProtectSystem=strict`, `ProtectHome`,
`RestrictAddressFamilies=AF_UNIX` (only jtop's socket; the connection is handed
over by systemd), `RuntimeMaxSec=1h` as a safety net.

**Layout:**

```
services/live-view/{README.md, agent/agent.py, app/agents.py, app/cli.py, app/web.py}
ansible/live-view.yml
ansible/templates/lab-live-agent.socket.j2, lab-live-agent@.service.j2, lab-live-agents.json.j2
```

### Deploy and update: one routine for every server (agreed 2026-11-22)

You edit only on the laptop (the repo); one Ansible command updates every
server. Nothing runs all the time: systemd listens on `9101` and starts
`agent.py` only while a viewer is connected.

```
LAPTOP (edit + test here)                 every server in [live_view]
services/live-view/agent/agent.py ─copy─▶ /opt/lab-live/agent.py       (same file everywhere)
ansible/templates/*.j2 ───── fill in ───▶ lab-live-agent.socket        (listens on 9101)
                             per host     lab-live-agent@.service      (+ jtop group if lab_live_jtop)

                                          the Pi only (viewer)
services/live-view/app/*.py ─── copy ───▶ /opt/lab-live/app/ + command `lab-live`
inventory [live_view] ──── generates ───▶ /etc/lab-live/agents.json    (the list of servers)
```

| Piece | Runs when | Always on? |
|---|---|---|
| Socket (systemd) | Listens on `9101`, no CPU | Yes (systemd itself) |
| `agent.py` | One per viewer connection; exits when the viewer leaves | No |
| `lab-live` (Pi) | When you type it | No (later `web.py` is the only real service) |

**Per-host differences come from the inventory, never from separate code:**

| Setting | Where | Effect |
|---|---|---|
| Group `[live_view]` | `inventory.ini` | Gets an agent + firewall `9101` (Tailscale only); listed in the Pi's `agents.json` |
| `lab_live_jtop=true` | Host line (Jetsons) | Adds `SupplementaryGroups=jtop`; the play **fails** if the `jtop` group is missing. Not `[gpu_nodes]`: a non-Jetson GPU has no jtop |
| Group `[live_view_viewer]` | `inventory.ini` (the Pi) | Gets `app/`, `agents.json`, `lab-live`; its own agent on `127.0.0.1:9101` |

**Tailscale policy:** one rule, `tag:gateway` → `autogroup:tagged` `tcp:9101`
(not only `tag:gpu`), so a new tagged server needs no policy change.

**Update routine** (from `~/home-lab/ansible`):

```bash
ansible-playbook live-view.yml --check --diff -K   # what would change
ansible-playbook live-view.yml -K                  # apply; the next connection runs the new code
```

**New server:** tailnet + tag → `inventory.ini` (`[lab]`, `[firewall]`, `[live_view]`)
→ `site.yml` → `live-view.yml`. It then shows up in `lab-live`.

Not chosen: `ansible-pull` (each server pulls the repo on a timer): needs a
GitHub push before every test, plus git and a timer on every server.

### Active users (design 2026-11-23)

One list under each card, **one line per person per kind of access** (several
pages or shells = one line with a count):

```
raspberrypi                                   CPU    Memory
├ polcarboni   ssh      laptop                  2 %   50 MB
├ lab-live     service  live view               1 %   40 MB
│   ├ dad      web/vpn  dad-phone, dad-pc     3 pages
│   └ anna     web/vpn  anna-laptop           1 page
└ system       (mariadb, prometheus, …)         3 %  400 MB
```

| Line | Usage | Comes from |
|---|---|---|
| Person (`ssh`, `shell`) | CPU, memory of their processes | Agent: processes per Linux user + login sessions |
| Service (e.g. `lab-live`) | CPU, memory of the service's processes | Agent, same measurement |
| Web user under a service | The service's own measure (pages open, since) | The service: `tailscale whois` gives account + device. CPU can't be split per viewer: one process serves everyone |
| System | Everything else as one total | Agent |

Later services (public website, translation) add lines the same way: the
service line has the real usage, its users are listed underneath. Public
visitors get a name like `user4821` (cookie) and their address in `from`.

### Next steps (new order 2026-11-22: no more installs by hand)

| # | Step | Where it runs | Done when |
|---|---|---|---|
| a ✅ | Collectors (`base`, `jetson`) + message format v1 in `agent.py` | Copy to `~`, run by hand | ✅ 2026-11-22: Jetson `gpu_pct`, `gpu_temp_c`, `power_w` (~5–6 W idle); Pi and laptop base fields only |
| b ✅ | `app/agents.py` + `app/cli.py`, `--agent NAME=HOST:PORT` (replaces `lab_live.py`) | Pi, from `~`; agents served by hand with `systemd-socket-activate` (README) | ✅ 2026-11-22: Pi + Jetson every second; agent stopped → `offline` on the Pi; back by itself within ~5 s (laptop test). Note: the Jetson had **no** `lab-live-agent.socket` loaded (hand install gone or never there) |
| c ✅ | `ansible/live-view.yml` (part 1 agents, part 2 viewer) + templates + inventory groups `[live_view]`, `[live_view_viewer]` + Jetson firewall `9101` + runbook [`live-view.md`](../runbooks/live-view.md). Built piece by piece (c1–c6). No hand install to remove (the Jetson had none) | Laptop | ✅ 2026-11-22: each piece dry run → apply → test |
| d ✅ | Policy rule `tag:gateway` → `autogroup:tagged:9101` + tests (rollback copy first) | Admin console + laptop | ✅ 2026-11-22: `lab-live` on the Pi shows both; offline/back; second run `changed=0`; idle: no agents; home Wi-Fi refused (ping control); member denied (policy test). The admin's laptop *can* reach `9101` (admins reach every port on tagged servers) |
| e | **Web part**, in small pieces (order agreed 2026-11-22: raw numbers first, layout later). Packages and files are installed with Ansible from e1 on; only *starting* `web.py` is by hand until e3 | | |
| e1 ✅ | `app/web.py` (aiohttp: `/` = page, `/events` = Server-Sent Events, 1 s) + `web/index.html` showing the **raw** values per server. Playbook part 2: `python3-aiohttp`, `web.py`, `/opt/lab-live/web/index.html` | Pi: `python3 /opt/lab-live/app/web.py` (listens on `127.0.0.1:8090`); laptop: `ssh -L 8090:127.0.0.1:8090 raspberrypi` → `http://localhost:8090` | Both servers' raw values every second; Jetson stopped → `offline` |
| e2 | **Layout** (design agreed 2026-11-22, see "Page design" below), in pieces: | | |
| e2a ✅ | TypeScript tools on the laptop (Ubuntu `nodejs` + `npm`; TypeScript + esbuild as project dev dependencies, pinned in `package-lock.json`); the playbook builds the page on the laptop and copies the result. Built files not committed | Laptop | Page unchanged, but built from TypeScript |
| e2b ✅ | Modular cards: `src/metrics.ts` (the value list: label, unit, percent/absolute), `src/card.ts` (name, online/offline, table with one column per value sent, Users open/close), made once and updated in place; basic styles (dark mode, phone width) | Page | ✅ 2026-11-22 on laptop and phone. Styling to improve later |
| e2c | Agent collector `users`: one line per Linux user with CPU %, memory, processes, type (`ssh`, `shell`, `service`, `system`) and, for SSH, the devices; message format v2 (see "Active users" below) | Agents | `users` list in the stream, checked with an SSH session open and closed |
| e2d | `web.py` notes who opened each page (`tailscale whois`) and adds one line per person (pages open, since) under its own service line | Pi | Two devices open the page: both people listed, with their page counts |
| e2e | Card: "N active" opens the list (service lines with their web users underneath) | Page | Laptop + phone show the list; nobody active → "nobody connected" |
| later | Circles 0–100 for percentage values | Page | |
| e3 ✅ | Nothing runs when idle: `lab-live-web.socket` (8090) starts **one** `web.py` on the first visit; it counts open pages (shown on the page, logged) and exits 60 s after the last one closed; restarted by the playbook only if running when its code changes | Pi | ✅ 2026-11-22: curl → started, `viewers: 1`; 70 s later `inactive` |
| e4 ✅ | Pi firewall rule 9: `8090` on `tailscale0` (rule 8 = Grafana `3000` copied in unchanged: it was already live from `feat/grafana`, and `firewall.yml` writes the whole file). No more tunnel | Laptop + phone | ✅ 2026-11-22: `http://raspberrypi:8090` on laptop and phone, `2 pages open`; stops 60 s after both close; starts again on the next visit |
| e5 | Access from the Tailscale policy (app capability, `tailscale whois`) | | |
| e6 | Runbook, ADR 0009 → Accepted | | |

jtop field names, checked 2026-11-22 (jetson-stats 4.3.2): `GPU` (%),
`Temp gpu` (°C), `Power TOT` (mW). Re-check after a jetson-stats upgrade:

```bash
python3 - <<'EOF'
from pprint import pprint
from jtop import jtop
with jtop() as j:
    j.ok()            # wait for the first reading
    pprint(j.stats)
EOF
```

## Page design (agreed 2026-11-22)

```
┌─ nvidia-jetson-orin-nx ─────────────────────────────── online ─┐
│   CPU    MEM    DISK    TEMP     GPU    GPU TEMP  POWER          │
│   1.4 %  9.7 %  41.8 %  55.1 °C  0.0 %  51.2 °C   5.2 W          │
│ ▾ Users                                                          │
│     USER         CPU     MEM     PROCESSES                       │
│     polcarboni   1.1 %   2.3 %   14                              │
└──────────────────────────────────────────────────────────────────┘
```

- **Modular:** every value is described once (key, label, unit, kind
  `percent` 0–100 or `absolute`). A card shows a column for each value its
  server sends: no layout change for a new server or a new value.
- **Now numbers; later** circles 0–100 for `percent`, numbers + unit for `absolute`.
- **Users menu** per card (open/close): CPU %, memory %, processes per Linux
  user, from the agent every 5 s (going through all processes every second
  would cost the Pi ~1–3 % CPU while someone watches).
- **Who sees user names:** everyone who may open the page sees the user
  menu of the servers they may see. Owner's decision 2026-11-22: the page is
  VPN-only (never public). This includes short-term visitors (e.g. guest
  accounts); if that should change, e5 can hide the menu for non-admins.

## Open questions for step 0 / 1

- Node.js from Ubuntu or the official LTS? **Proposed:** Ubuntu's `nodejs` + `npm`, tools inside the project. To confirm in e2a. The Pi never needs Node.js.
- Frontend: plain TypeScript + DOM, or a library? **Proposed:** plain TypeScript + DOM (no dependencies; circles drawn with SVG). To confirm in e2a.
- ~~Agent message format~~: agreed 2026-11-22 (see Architecture).
- Laptop as a third machine later (agent only works while it's on).

## Before starting

- **Grafana (ADR 0008 phase 2)** is on branch `feat/grafana`, dry-run only: apply
  it and change the admin password, then merge. If its Pi firewall rule
  (`3000`) was already applied, don't run `firewall.yml` from a branch without it.
