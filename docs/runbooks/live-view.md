# Runbook: live view (`lab-live`)

Goal: live usage of every lab server, about every second, with one command on
the Pi ([ADR 0009](../adr/0009-live-view.md)). The code is edited only on the
laptop; one Ansible command updates every server. Nothing runs while nobody
watches.

Status: terminal viewer installed and checked 2026-11-22 (Pi + Jetson, section 3).
Web page live since 2026-12-02 at `https://lab.polcarboni.dev`, VPN only
(section 2.5; [lab site runbook](lab-site.md)). Agents v2 (users table) as the
fixed user `lab-live` ([ADR 0017](../adr/0017-live-view-agent-fixed-user.md)).
Admin tools on the page since 2026-12-05 (section 8): commands pop-ups and
admin guides live; process actions only as a simulation in the preview
([ADR 0020](../adr/0020-live-view-process-actions.md)).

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

### 2.5 Web page

Part 2 of the playbook also installs the page: `web.py` (Python, `aiohttp`),
`index.html` and `app.js` (TypeScript from the website repo's `tools/lab/`, last
pushed version, built **on the laptop** with `npm ci` + `npm run build`; the Pi
needs no Node.js), and `lab-live-web.socket` on
`127.0.0.1:8090` (localhost only since [ADR 0019](../adr/0019-lab-users-page.md)
phase 1: only Caddy reaches it). systemd starts `web.py` on the first visit; it exits by itself 60 s
after the last page was closed. Visitors open it through Caddy at
`https://lab.polcarboni.dev` ([ADR 0016](../adr/0016-vpn-only-lab-site.md));
the look files (`/css/`, `/js/`, `/img/`) come from Caddy too, so the page
needs the lab site.

Only the page part: `ansible-playbook live-view.yml --tags viewer --check --diff -K`,
then without `--check`. A running `web.py` is restarted by the handler
"Restart web page if running".

**Check** (laptop, VPN on):

```bash
curl -sSI https://lab.polcarboni.dev/app.js | grep -iE '^(HTTP|cache-control)'
```

Expected: `HTTP/2 200` and `cache-control: no-cache` (browsers ask before
reusing their copy, so they get a new `app.js` after an update). Then the
page in the browser: one card per server, values every second.

Log (visitors connecting and leaving, idle exit): `journalctl -u lab-live-web`.

**Rollback** (Pi): `sudo systemctl disable --now lab-live-web.socket lab-live-web.service`,
then `sudo rm -rf /opt/lab-live/web /etc/systemd/system/lab-live-web.*` and
`sudo systemctl daemon-reload`.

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

1. Edit and test on the laptop ([README](../../services/live-view/README.md): "Try it by hand",
   "Preview the page").
2. `ansible-playbook live-view.yml --check --diff -K`: only the files you changed.
   Only one part: `--tags agent` (every server) or `--tags viewer` (the Pi: `web.py`, the page).
3. `ansible-playbook live-view.yml --diff -K` (same tags).
4. **Check on the live system**, not only in the repo: e.g. the header in 2.5,
   or the values on the page. (2026-12-03: a fix was committed but never
   deployed; only the live check showed it.)

Agents: nothing to restart. The next connection starts the new `agent.py`; a
running viewer keeps its old agent until it reconnects (at the latest after
`RuntimeMaxSec=1h`). To switch at once: `sudo systemctl stop 'lab-live-agent@*'`
on that server (the viewer reconnects within ~5 s). The page: the handler
restarts `web.py`; a normal reload in the browser is enough. If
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
| Jetson without GPU values | `sudo journalctl --since today \| grep 'lab-live-agent:'` (without `sudo` the system log stays empty); `systemctl status jtop`; `ls -l /run/jtop.sock` (group `jtop`) |
| Jetson without GPU values right after a boot | Normal for up to 30 s: the agent can start before jtop (`collector Jetson not started, retrying every 30 s`), then `collector Jetson started`. The Jetson's clock is wrong for a moment after boot (no battery clock), so log times can look like "yesterday" |
| The page shows an old version after an update | `curl -sSI https://lab.polcarboni.dev/app.js` must show `cache-control: no-cache`; if not, the Pi runs an old `web.py`: `grep -c NO_CACHE /opt/lab-live/app/web.py` (expected `3`), then `--tags viewer` again |
| Page: `502` from Caddy | `systemctl status lab-live-web.socket` |
| Graphs 1 h … 1 day: "History not available: Prometheus not reachable" | On the Pi: `systemctl status prometheus`; `curl -s localhost:9090/-/ready`. web.py asks `http://127.0.0.1:9090` (`--prometheus`) |
| A history graph stays empty, the others work | Its query finds nothing on that server: test it on the Pi, e.g. `curl -sG localhost:9090/api/v1/query --data-urlencode 'query=node_hwmon_temp_celsius{instance="raspberrypi"}'` (queries in `app/history.py`) |
| (i) panel: "No device info yet", or a Jetson without JetPack / L4T / CUDA | The agent on that server is older than the page: `grep -c device_info /opt/lab-live/agent.py` (expected `2` or more), else `--tags agent`. Running agents keep the old code: `sudo systemctl stop 'lab-live-agent@*'` there, the page reconnects within ~5 s and fetches the new info. Jetson extras appear only once jtop is ready (up to 30 s after a boot) |
| `lab-live: can't read the list of agents` | `/etc/lab-live/agents.json` missing: run the playbook |
| Playbook stops at "The jtop group exists" | jetson-stats missing on that server, or `lab_live_jtop=true` on the wrong host |

## 8. Admin tools on the page

Only for the `admin` role (from the Tailscale policy, [lab users runbook §7](lab-users.md#7-phase-2-roles-from-tailscale)).
Members see the same pages without them.

| Tool | Where | What it does | State |
|---|---|---|---|
| **Commands** pop-up | Terminal button in the corner of each card (live view and users page) | The shell commands that give the same data as the card, ready to copy. Marks the ones the page's code runs itself | Live |
| **Admin guide** | One button above the cards (live view: processes and services; users page: accounts) | General commands for working by hand on a machine. CAPITALS (`NAME`, `PID`, …) are placeholders; commands that change the system are marked | Live |
| **Manage** pop-up | Button on a machine card | A person's processes with Stop / Kill / Lower priority, and Restart for the services on the restart list. Every action asks to confirm; `web.py` checks role, `Origin`, allow-list and that the PID is still the same process, and logs it | ⏸ On hold. **Simulation only** ([ADR 0020](../adr/0020-live-view-process-actions.md) phase 0): `web.py --simulate-actions`, made-up processes, preview only. The Pi runs without the flag, so the button isn't there |

The commands are no secret (they are in the page's code, in the website repo:
`tools/lab/src/commands.ts` and `guides.ts`); admins only keeps the members' pages simple. The
runbooks stay the full reference.

**Try the simulation** (laptop, nothing touches the Pi):

```bash
services/live-view/dev/preview.sh          # admin view, with --simulate-actions
ROLE=view services/live-view/dev/preview.sh   # member view: no admin tools
```

Open `http://127.0.0.1:8090/live-view/`, then **Manage** on a card. Real
actions on the machines (ADR 0020 phases 1–2) are not built.
