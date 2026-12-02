# Runbook: live view (`lab-live`)

Goal: live usage of every lab server, about every second, with one command on
the Pi ([ADR 0009](../adr/0009-live-view.md)). The code is edited only on the
laptop; one Ansible command updates every server. Nothing runs while nobody
watches.

Status: installed and checked 2026-11-22 (Pi + Jetson, section 3). Web page: later
([plan](../plans/live-view.md), step e).

## 1. How it works

```
LAPTOP (edit + test here)                 every server in [live_view]
services/live-view/agent/agent.py ─copy─▶ /opt/lab-live/agent.py       (same file everywhere)
ansible/templates/*.j2 ───── fill in ───▶ lab-live-agent.socket        (listens on 9101)
                             per host     lab-live-agent@.service      (+ jtop group if lab_live_jtop)

                                          the Pi only (viewer)
services/live-view/app/*.py ─── copy ───▶ /opt/lab-live/app/ + command `lab-live`
inventory [live_view] ──── generates ───▶ /etc/lab-live/agents.json    (the list of servers)
```

| Part | Runs when | Always on? |
|---|---|---|
| Socket (`lab-live-agent.socket`) | Listens on `9101`, uses no CPU | Yes (it's systemd itself) |
| Agent (`lab-live-agent@<n>.service` → `agent.py`) | One per viewer connection; exits when the viewer leaves | No |
| `lab-live` (Pi) | When you type it | No |

**Who can reach an agent:**

| From | Pi agent (`127.0.0.1:9101`) | Jetson agent (`9101` on `tailscale0`) |
|---|---|---|
| The Pi itself | ✅ | ✅ policy `tag:gateway` → `autogroup:tagged` `tcp:9101` |
| The admin's laptop (Tailscale) | ❌ localhost only | ✅ admins reach every port on tagged servers (like Prometheus' `9100`) |
| A member | ❌ | ❌ no policy rule (policy test) |
| The home network | ❌ | ❌ host firewall: `tailscale0` only |

**Repo file → server:**

| File in the repo | Becomes |
|---|---|
| `ansible/live-view.yml` | The playbook: part 1 agents (`[live_view]`), part 2 viewer (`[live_view_viewer]`) |
| `ansible/inventory.ini`: `[live_view]`, `[live_view_viewer]`, `lab_live_listen`, `lab_live_jtop` | Which servers; the Pi on localhost; jtop on the Jetson. Defaults in `group_vars/all/main.yml` |
| `services/live-view/agent/agent.py` | `/opt/lab-live/agent.py` |
| `ansible/templates/lab-live-agent.socket.j2`, `lab-live-agent@.service.j2` | `/etc/systemd/system/` (fixed system user `lab-live`, [ADR 0017](../adr/0017-live-view-agent-fixed-user.md); read-only system, 128 MB, max 1 h) |
| `services/live-view/app/agents.py`, `cli.py` | Pi: `/opt/lab-live/app/`, started by `/usr/local/bin/lab-live` |
| `ansible/templates/lab-live-agents.json.j2` | Pi: `/etc/lab-live/agents.json`. Other servers' Tailscale addresses are looked up during the run (`tailscale ip -4`), never stored in the repo |
| `ansible/files/firewall/nvidia-jetson-orin-nx.rules.v4` / `.v6`, rule 8 | `9101` open on `tailscale0` |
| `tailscale/policy.hujson` | The Pi → tagged servers `tcp:9101`, plus tests (applied in the admin console) |

All Ansible commands run on the **laptop**, from `~/home-lab/ansible`.

---

## 2. First install

The order used on 2026-11-22: agents first (listening, but unreachable from
outside), then open the two doors one at a time, then the viewer.

### 2.1 Agents (playbook part 1)

```bash
ansible-playbook live-view.yml --check --diff -K    # dry run
ansible-playbook live-view.yml --diff -K
```

**Expected:** dry run shows the folder, `agent.py`, service and socket as new;
the socket task fails and is *ignored* (the unit doesn't exist yet in a dry
run). Real run: `failed=0`, `ignored=0`.

**Check** on each server:

```bash
systemctl status lab-live-agent.socket --no-pager     # active (listening)
timeout 4 cat < /dev/tcp/127.0.0.1/9101               # 3 JSON lines (Jetson: with gpu_pct, power_w)
sleep 2; systemctl list-units 'lab-live-agent@*' --no-pager   # 0 loaded units
getent passwd lab-live                                # lab-live:x:<below 1000>:…:/nonexistent:/usr/sbin/nologin
```

(Right after `cat` ends, the agent may still show for up to 1 s: it notices
the viewer left at its next line.)

**Check the users list** (format v2) on each server, readable. `head -2` stops
after two lines by itself; don't use `timeout` in front of a pipe like this:
it stops the whole chain and nothing is printed ("Terminated").

```bash
head -2 < /dev/tcp/127.0.0.1/9101 | tail -1 | python3 -c '
import json,sys; m=json.loads(sys.stdin.read()); print("format v", m["v"], "| values:", [k for k in m if k not in ("v","host","time","users")])
for u in m.get("users", []): print(" ", u["type"], u["name"], "| sessions", u["sessions"], "| from", u["from"])'
```

Expected: `format v 2`, the values (Jetson: also `gpu_pct`, `gpu_temp_c`,
`power_w`), then one line per user: you as `ssh <name> | sessions 1 | from
['100.x.y.z']`, `service <number>` for programs running as temporary users,
and `system`. No user lines: `journalctl -u 'lab-live-agent@*' --since -5min`.

**Rollback** (each server):

```bash
sudo systemctl disable --now lab-live-agent.socket
sudo rm /etc/systemd/system/lab-live-agent.socket /etc/systemd/system/lab-live-agent@.service
sudo rm -r /opt/lab-live
sudo systemctl daemon-reload
```

### 2.2 Door 1: Jetson host firewall

Keep an SSH session to the Jetson open until the check is done.

```bash
ansible-playbook firewall.yml --check --diff -K --limit nvidia-jetson-orin-nx
ansible-playbook firewall.yml --diff -K --limit nvidia-jetson-orin-nx
```

`--limit`: the Pi needs no rule (its agent is on localhost), and other
branches' Pi firewall changes stay untouched.

**Expected:** `rules.v4` and `rules.v6` changed, one added line each
(`--dport 9101 … "lab-live agent"`), `Reload firewall`, `failed=0`.

**Check:** on the Jetson `sudo iptables-legacy -t mangle -L LAB-INPUT -n | grep 9101`
→ one `ACCEPT … tcp dpt:9101` line; from a new terminal `ssh nvidia-jetson-orin-nx hostname` works.
From the Pi `timeout 4 bash -c 'cat < /dev/tcp/nvidia-jetson-orin-nx/9101'; echo "exit $?"`
→ still `exit 124` without lines (door 2 closed).

**Rollback:** remove the line from both files, run the same command again.

### 2.3 Door 2: Tailscale policy

1. Rollback copy: `cp tailscale/policy.private.hujson tailscale/policy-before-live-view.private.hujson`
   (gitignored). Check it matches the console (the console reformats the
   layout on save; compare the rules, not the line breaks).
2. Add the rule and tests to `policy.private.hujson` (and `policy.hujson`, the public copy).
3. Admin console → **Access controls** → **JSON editor** → select all → paste → **Save**.

**Check** (wait ~10 s for the policy to reach the devices): from the Pi the
same `cat` command now prints the Jetson's lines.

**Rollback:** paste the rollback copy → **Save**.

### 2.4 Viewer (playbook part 2)

The same playbook; part 1 now shows `ok` everywhere.

```bash
ansible-playbook live-view.yml --check --diff -K
ansible-playbook live-view.yml --diff -K
```

**Expected:** on the Pi the two folders, `agents.py`, `cli.py`, `agents.json`
(Pi → `127.0.0.1:9101`, Jetson → its Tailscale address `:9101`) and
`/usr/local/bin/lab-live` as new. The `--diff` shows the real Tailscale
address: fine on screen, never paste it into the repo.

**Rollback** (Pi): `sudo rm -rf /opt/lab-live/app /etc/lab-live /usr/local/bin/lab-live`

---

## 3. Checks (all passed 2026-11-22)

| # | Where | Command | Expected |
|---|---|---|---|
| 1 ✅ | Pi | `lab-live` | Every second: `raspberrypi` and `nvidia-jetson-orin-nx`, the Jetson with `gpu`, `gpu temp`, `power` |
| 2 ✅ | Jetson, while `lab-live` runs | `sudo systemctl stop lab-live-agent.socket 'lab-live-agent@*'` | Pi: Jetson `offline … (connection closed)`, then `Connect call failed`; the Pi line keeps going |
| 3 ✅ | Jetson | `sudo systemctl start lab-live-agent.socket` | Pi: Jetson back by itself within ~5–10 s |
| 4 ✅ | Laptop | `ansible-playbook live-view.yml --diff -K` (again) | `changed=0` on both |
| 5 ✅ | Jetson, no viewer running | `systemctl list-units 'lab-live-agent@*' --no-pager` | `0 loaded units listed` (nothing runs when idle) |
| 6 ✅ | Laptop, `sudo tailscale down` | `ping -c 2 <Jetson home address>` then `timeout 4 bash -c 'cat < /dev/tcp/<Jetson home address>/9101'; echo "exit $?"`, then `sudo tailscale up` | Ping answers (right address, reachable), but `9101` gives `exit 124` without lines: the firewall blocks it outside Tailscale |
| 7 ✅ | Policy | Member → `tag:gpu:9101` deny test | Policy saved (Tailscale refuses to save if a test fails) |

The Jetson's home address: on the Jetson `ip -4 addr show wlP1p1s0 | grep inet`
(cable: `enP8p1s0`). The ping in check 6 is the control: without it, a wrong
address would also give `exit 124`.

---

## 4. After a code change

1. Edit and test on the laptop ([README](../../services/live-view/README.md): "Try it by hand").
2. `ansible-playbook live-view.yml --check --diff -K`: only the files you changed.
3. `ansible-playbook live-view.yml --diff -K`.

Nothing to restart: the next connection starts the new `agent.py`; a running
`lab-live` reconnects by itself (at the latest after `RuntimeMaxSec=1h`). If
you change the **message format**, raise `FORMAT_VERSION` in `agent.py` and
`agents.py` together.

## 5. Adding a server

| # | Step | Where |
|---|---|---|
| 1 | Join the tailnet, give it a tag | Server + admin console |
| 2 | Add it to `[lab]` and `[firewall]` in `inventory.ini`; firewall file `files/firewall/<name>.*` with `9101` on `tailscale0` | Repo |
| 3 | `site.yml`, then `firewall.yml --limit <name>` (dry run first) | Laptop |
| 4 | Add it to `[live_view]` (`lab_live_jtop=true` if it's a Jetson) | `inventory.ini` |
| 5 | `ansible-playbook live-view.yml --diff -K` | Laptop |

No policy change (`autogroup:tagged`), no code change: it appears in `lab-live`.

## 6. Good to know

- **Stopping the socket only blocks new viewers.** With `Accept=yes` every
  connection is its own unit (`lab-live-agent@<n>.service`); a running viewer
  keeps its agent. To end everything: `sudo systemctl stop lab-live-agent.socket 'lab-live-agent@*'`.
- Inventory values are text: `lab_live_jtop=true` is the string `"true"`.
  The templates and the playbook always use `lab_live_jtop | bool`.
- After a policy change, wait ~10 s before testing: the first try can still be refused.

## 7. Troubleshooting

| Symptom | Look at |
|---|---|
| A server always `offline (no answer)` | Policy (the Pi → that server `9101`), its firewall rule, `systemctl status lab-live-agent.socket` there |
| `offline (Connect call failed …)` | The socket isn't listening: `systemctl status lab-live-agent.socket` |
| Jetson without GPU values | `journalctl -u 'lab-live-agent@*' -n 20`; `getent group jtop`; `systemctl status jtop` |
| `lab-live: can't read the list of agents` | `/etc/lab-live/agents.json` missing: run the playbook |
| Playbook stops at "The jtop group exists" | jetson-stats missing on that server, or `lab_live_jtop=true` on the wrong host |
