# live-view (WIP)

Live usage of the lab servers, about every second ([ADR 0009](../../docs/adr/0009-live-view.md)).
**Work in progress:** the terminal viewer (`lab-live` on the Pi) is installed
with Ansible and checked (2026-11-22); the web page is next. Install, update,
add a server: [runbook](../../docs/runbooks/live-view.md). Plan:
[docs/plans/live-view.md](../../docs/plans/live-view.md).

| File | Runs on | Job |
|---|---|---|
| `agent/agent.py` | Every server | Runs the collectors (`Base` everywhere, `Jetson` where jtop exists), prints one JSON line per second (message format v1) |
| [`ansible/templates/lab-live-agent.socket.j2`](../../ansible/templates/lab-live-agent.socket.j2) | Every server | systemd listens on `9101` (Pi: localhost only) and starts one agent per connection |
| [`ansible/templates/lab-live-agent@.service.j2`](../../ansible/templates/lab-live-agent@.service.j2) | Every server | One agent for one connection, as the fixed system user `lab-live` ([ADR 0017](../../docs/adr/0017-live-view-agent-fixed-user.md); + `jtop` group where `lab_live_jtop`), read-only system; exits when the viewer leaves |
| `app/agents.py` | Pi | One connection per server: keeps the latest values, reconnects every 5 s, marks `offline` |
| `app/cli.py` | Pi | The `lab-live` command: prints every server once per second |

## How it works

1. `lab-live` on the Pi connects to every agent in `/etc/lab-live/agents.json`
   (or `--agent NAME=HOST:PORT`).
2. systemd on each server accepts the connection and starts `agent.py`; its
   output *is* the connection.
3. Every second each agent sends one line; the viewer prints all servers on
   its own 1 s clock, so a slow or missing server can't hold up the others.
4. A server that stops answering shows `offline` and comes back by itself.
5. `Ctrl+C`: the connections close, each agent's next write fails and it exits.

**Idle:** no process of ours runs; only systemd holds the open port.
Check: `systemctl list-units 'lab-live-agent@*'` → `0 loaded units`.

## Device info (the (i) button)

The (i) after a server's name opens what the device **is**: model, OS,
kernel, CPU, memory and disk size, up since; on a Jetson also JetPack, L4T,
CUDA and the module. Read **on the device itself**, once per connection.

```
agent (device) ── 1st line of each connection: values + "info" ──▶ agents.py (Pi): keeps it per server
                                                                     │ boot_time = Pi clock − uptime_s
page ◀── /events every 1 s: values + info_at (a time only) ──────────┤
page ── GET /info, only when a server's info_at changes ────────────▶┘
```

| Question | Answer |
|---|---|
| When is it read? | When the agent starts, i.e. for every new connection: the first visitor, a reconnect after an outage or reboot, a `RuntimeMaxSec` restart. Not every second |
| When does the page fetch it? | On opening, and when a server's `info_at` changes (it reconnected). One small request, not part of the per-second stream |
| Server offline? | The panel keeps the **last known** info and says so; "up since" shows only the date (it may have rebooted since) |
| Jetson, jtop not ready at boot? | The info is sent again as soon as the Jetson collector starts (retry every 30 s), now with JetPack / L4T / CUDA |

Where each value comes from (no root needed):

| Field | Source |
|---|---|
| Model | `/proc/device-tree/model` (Pi, Jetson); PCs: `/sys/class/dmi/id/sys_vendor` + `product_name` |
| OS | `PRETTY_NAME` in `/etc/os-release` |
| Kernel, CPU architecture | `platform.release()`, `platform.machine()` (= `uname -r`, `uname -m`) |
| CPU model | `model name` in `/proc/cpuinfo` (the Pi has none: left out) |
| Cores, memory, disk `/` | `psutil` |
| Up since | `uptime_s` from `CLOCK_BOOTTIME`; the **Pi** computes the boot time with its own clock |
| JetPack, L4T, CUDA, module | jtop's board info (Jetson collector) |

**Why the uptime and not the device's boot time:** a Jetson has no battery
clock. Right after a boot its wall clock is still at the last saved time
(seen 2026-12-03: logs said "22:59 yesterday" for a boot at 11:18). A boot
time computed on the device then would be wrong until the next reconnect.
Seconds since boot (`CLOCK_BOOTTIME`) don't depend on the wall clock, and the
Pi's clock is synchronised, so `Pi now − uptime` is right from the start.

Message format: `"info"` is an optional object in the first line, still
format **v2** (an older page or `lab-live` ignores it). Field names as in
the tables above, sizes in GiB (`mem_total_gb`, `disk_total_gb`).

## Graphs (ADR 0018)

One graph per value under each card; one row of range buttons for all of
them: **1 min** from the live values (kept in the browser), **1 h, 6 h, 12 h,
1 day** from Prometheus on the Pi ([ADR 0018](../../docs/adr/0018-live-view-graphs.md)).

```
page ── /graphs ──────────────────────────▶ web.py: ranges + which values have history
page ── /history?server=…&metric=…&range=… ▶ web.py ── query_range ──▶ Prometheus (127.0.0.1:9090)
```

| Topic | How |
|---|---|
| Safety | The page sends names only; `app/history.py` builds the query. Anything not in the lists: `400`. Prometheus stays owner-only |
| Ranges and queries | Built into `app/history.py`; a JSON file with the same shape overrides them (`--graphs`, default `/etc/lab-live/graphs.json` if present) |
| Matching the cards | Same formulas as the agent: CPU = 1 − idle rate; MEM = (total − available) / total; DISK = used / (used + available), like `df`; TEMP = hottest sensor from hwmon or the thermal zones (the Jetson has temperatures only in the thermal zones) |
| Points | 1 h: every 30 s (Prometheus collects every 30 s); 6 h / 12 h / 1 day: 2 / 4 / 8 min; refreshed every 30 s; gaps where there was no data |
| No history | GPU, GPU TEMP, POWER (not in Prometheus yet, ADR 0008 phase 5): live minute only |
| Offline server | Graphs stay, grey, still moving with the time |
| Preview | `dev/mock_prometheus.py` answers like Prometheus (made-up day, gaps); `preview.sh` starts it |

## Try it by hand (no install)

`systemd-socket-activate` does the socket's job only while it runs, as your
user (who can read jtop). Copy `agent/agent.py` to every server and
`app/agents.py`, `app/cli.py` to the Pi, then:

```bash
# Jetson
systemd-socket-activate -l 8000 -a --inetd python3 ~/agent.py
# Pi, terminal 1
systemd-socket-activate -l 127.0.0.1:9101 -a --inetd python3 ~/agent.py
# Pi, terminal 2
python3 ~/cli.py --agent raspberrypi=127.0.0.1:9101 --agent nvidia-jetson-orin-nx=nvidia-jetson-orin-nx:8000
```

Tested 2026-11-22: both servers every second (GPU and power on the Jetson);
stopping an agent → `offline` (Pi + Jetson); starting it again → back within
~5 s (tested on the laptop).

## Preview the page (laptop, website look)

The page uses the website's look ([ADR 0016](../../docs/adr/0016-vpn-only-lab-site.md),
[lab site runbook](../../docs/runbooks/lab-site.md) section 6). On the Pi,
Caddy serves those files; on the laptop `web.py --look` does. From `~/home-lab`,
two terminals:

```bash
# 1. an agent for the laptop itself
systemd-socket-activate -l 127.0.0.1:9101 -a --inetd python3 services/live-view/agent/agent.py
# 2. the page, with the look from the last website deploy (or ~/website/_site)
python3 services/live-view/app/web.py --agent laptop=127.0.0.1:9101 --look ~/.cache/home-lab/website-deploy/_site
```

Open `http://127.0.0.1:8090`. `index.html` is read on every load: edit, then
`Ctrl+Shift+R`. The page's source is in the website repo (`tools/lab/`): after a
change in `src/`, run `npm run build` there (or use `dev/preview.sh`, which rebuilds by itself).
`Ctrl+C` in both terminals to stop.

**With simulated servers** (the Pi and the Jetson, made-up values that move;
nothing on the real servers is needed): one command, `Ctrl+C` stops everything.

```bash
services/live-view/dev/preview.sh                   # look from the last website deploy
services/live-view/dev/preview.sh ~/website/_site   # or another website build
```

`dev/mock_agent.py` sends the same messages as the real agent (format v2):
CPU in 40 s waves, on the Jetson a 20 s GPU burst every minute, a users table
with placeholder names, and now and then a server down (Pi: "no answer",
Jetson: "connection closed"). `.ts` changes rebuild `app.js` by themselves
(esbuild watch), and the page reloads itself after a change to `index.html` or
`app.js` (`web.py --dev-reload`, preview only). Other ports:
`PAGE_PORT=8091 PI_PORT=9211 JETSON_PORT=9212 services/live-view/dev/preview.sh`.
