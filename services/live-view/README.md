# live-view (WIP)

Live usage of the lab machines, about every second ([ADR 0009](../../docs/adr/0009-live-view.md)).
**Work in progress:** a terminal-only prototype. Architecture, progress and next
steps: [docs/plans/live-view.md](../../docs/plans/live-view.md).

| File | Runs on | Job |
|---|---|---|
| `agent/agent.py` | Every machine | Prints this machine's usage as one JSON line per second |
| `agent/lab-live-agent.socket` | Jetson | systemd listens (temporary port `8000`) and starts one agent per connection |
| `agent/lab-live-agent@.service` | Jetson | One agent for one connection, as a throw-away user; exits when the viewer leaves |
| `app/lab_live.py` | Pi | Reads the Jetson agent, adds the Pi's own numbers, prints both |

## How it works

1. `python3 lab_live.py` on the Pi connects to the Jetson.
2. systemd on the Jetson accepts the connection and starts `agent.py`; its output
   *is* the connection.
3. Every second the agent sends one line; the Pi prints it with its own numbers.
4. `Ctrl+C`: the connection closes, the agent's next write fails and it exits.

**Idle:** no process of ours runs on either machine; only systemd holds the
open port on the Jetson. Check: `systemctl list-units 'lab-live-agent@*'` → `0 loaded units`.

## Try it (by hand, until Ansible installs it)

On the Jetson (once):

```bash
sudo install -D -m 644 ~/agent.py /opt/lab-live/agent.py
sudo install -m 644 ~/lab-live-agent.socket ~/lab-live-agent@.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now lab-live-agent.socket
```

On the Pi (with `agent.py` next to `lab_live.py`):

```bash
python3 ~/lab_live.py            # --jetson HOST:PORT to override
```

Rollback (Jetson):

```bash
sudo systemctl disable --now lab-live-agent.socket
sudo rm /etc/systemd/system/lab-live-agent.socket /etc/systemd/system/lab-live-agent@.service
sudo rm -r /opt/lab-live
sudo systemctl daemon-reload
```
