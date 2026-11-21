# Plan: live view (ADR 0009)

_Status: planned 2026-11-21, starts 2026-11-22. Branch `feat/live-view`._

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

## Open questions for step 0 / 1

- Node.js from Ubuntu or the official LTS? (The Pi is not affected either way.)
- Frontend: plain TypeScript + DOM, or a small library (e.g. for gauges/charts)?
- Agent message format: one JSON object per line; agree the fields in step 1.
- Laptop as a third machine later (agent only works while it's on).

## Before starting

- **Grafana (ADR 0008 phase 2)** is on branch `feat/grafana`, dry-run only: apply
  it and change the admin password, then merge. If its Pi firewall rule
  (`3000`) was already applied, don't run `firewall.yml` from a branch without it.
