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
`Ctrl+Shift+R`. After a change in `web/src/`: `npm run build` in `web/`.
`Ctrl+C` in both terminals to stop.
