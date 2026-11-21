# Plan: live view (ADR 0009)

_Status: in progress (WIP: terminal prototype) since 2026-11-22. Branch `feat/live-view`._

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

### Next steps (replace steps 1–2 above; then 3–5 as planned)

| # | Step | Done when |
|---|---|---|
| a | **First:** on the Jetson, print jtop's field names (below). Then collectors + message format + jtop collector | `python3 agent.py`: GPU fields on the Jetson, none on the Pi |
| b | `agents.py` + `cli.py` with `--agent` | `lab-live` shows both; with the Jetson socket stopped it shows `offline` and recovers |
| c | Port `9101`: policy + Jetson firewall (with rollback), Pi agent on localhost | Works from the Pi; from the laptop `nc <jetson> 9101` is refused |
| d | `ansible/live-view.yml` (replaces the hand install) | Dry run, apply, second run `changed=0` |
| e | Web part (`web.py` + TypeScript page) | Step 3 of the table above |

jtop check (field names change between versions; 4.3.2 is installed):

```bash
python3 - <<'EOF'
from pprint import pprint
from jtop import jtop
with jtop() as j:
    j.ok()            # wait for the first reading
    pprint(j.stats)
EOF
```

## Open questions for step 0 / 1

- Node.js from Ubuntu or the official LTS? (The Pi is not affected either way.)
- Frontend: plain TypeScript + DOM, or a small library (e.g. for gauges/charts)?
- ~~Agent message format~~: agreed 2026-11-22 (see Architecture).
- Laptop as a third machine later (agent only works while it's on).

## Before starting

- **Grafana (ADR 0008 phase 2)** is on branch `feat/grafana`, dry-run only: apply
  it and change the admin password, then merge. If its Pi firewall rule
  (`3000`) was already applied, don't run `firewall.yml` from a branch without it.
