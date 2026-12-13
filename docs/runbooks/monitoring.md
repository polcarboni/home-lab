# Runbook: monitoring (Prometheus + Grafana)

Goal: the Pi collects stats from every lab machine and keeps them for 30
days; dashboards for the owner
([ADR 0008](../adr/0008-monitoring-prometheus-grafana.md)). The planned status
page for VPN users was replaced by the lab site ([lab site runbook](lab-site.md)).

Status: phase 1 applied and checked 2026-11-21 (results in section 3). Phase 2 (Grafana, section 4) applied 2026-11-21, all checks in 4.4 passed 2026-11-23.

## 1. How it works

| Part | Where | Port | Who can reach it |
|---|---|---|---|
| node_exporter | Pi | `9100`, localhost only | Prometheus on the Pi |
| node_exporter | Jetson | `9100` on `tailscale0` | Pi only (Tailscale policy) and admin |
| Prometheus | Pi | `9090` on `tailscale0` | Admin only (Tailscale policy) |
| Grafana | Pi | `3000` on `tailscale0` | Admin only (Tailscale policy); login required |

| File in the repo | Becomes on the node |
|---|---|
| `ansible/monitoring.yml` | The playbook |
| `ansible/templates/prometheus.yml.j2` | `/etc/prometheus/prometheus.yml` (what to collect), checked with `promtool` |
| `ansible/templates/prometheus.default.j2` | `/etc/default/prometheus` (keep 30 days, max 2 GB) |
| `ansible/templates/prometheus-node-exporter.default.j2` | `/etc/default/prometheus-node-exporter` (listen address) |
| `[monitored]`, `[monitoring_server]` in `ansible/inventory.ini` | Which nodes are watched, which one runs Prometheus |
| `ansible/files/firewall/raspberrypi.nft` rules 7, 8 | `9090`, `3000` open on `tailscale0` |
| `ansible/templates/grafana.ini.j2` | `/etc/grafana/grafana.ini` (only changed settings: no sign-up, no anonymous, no reports to Grafana Labs) |
| `ansible/templates/grafana-datasources.yaml.j2` | Data source "Prometheus" (`localhost:9090`) |
| `ansible/templates/grafana-dashboards.yaml.j2` + `ansible/files/grafana/dashboards/*.json` | Dashboards in the Grafana folder **Lab** (read-only in the UI) |

The Jetson's address in the Prometheus config is looked up on the Pi while the
playbook runs (`tailscale ip -4`), so it's never stored in the repo.

All commands below run on the **laptop**, from `~/home-lab/ansible`. The Pi and
the Jetson are headless: checks go through SSH.

---

## 2. Phase 1: install

### 2.1 Before you start

```bash
cd ~/home-lab/ansible
```

Keep an SSH session open to the Pi (step 2.2 changes its firewall):

```bash
ssh raspberrypi
```

### 2.2 Open 9090 on the Pi (firewall)

```bash
ansible-playbook firewall.yml --check --diff -K --limit raspberrypi
```

**Expected:** the diff shows only rule 7 (`tcp dport 9090`), then `failed=0`.

```bash
ansible-playbook firewall.yml --diff -K --limit raspberrypi
```

**Expected:** `failed=0`. Then, from a **new** terminal: `ssh raspberrypi true`
returns without error (SSH still works).

### 2.3 Install node_exporter and Prometheus

```bash
ansible-playbook monitoring.yml --check --diff -K
```

**Expected:** `failed=0`. The first time, the "enabled at boot and running" tasks
show an error that's **ignored** (the programs aren't installed yet in a dry
run). The package lists are short: only `prometheus-node-exporter` (Jetson);
plus `prometheus`, `promtool` and some `libjs-…` web libraries (Pi). If apt
wants `smartmontools`, `ipmitool` or `openipmi`, the "no recommends" setting is
missing. The diff shows the three config files; the Prometheus config lists the
Jetson with a `100.x` address.

```bash
ansible-playbook monitoring.yml --diff -K
```

**Expected:** `failed=0`. A second run must report `changed=0`.

---

## 3. Phase 1: check

### ✅ Must work

| # | Command | Expected |
|---|---|---|
| 1 | `ssh raspberrypi 'systemctl is-active prometheus prometheus-node-exporter'` | `active` twice |
| 1b | `ssh nvidia-jetson-orin-nx 'systemctl is-active prometheus-node-exporter'` | `active` |
| 2 | `ssh nvidia-jetson-orin-nx 'curl -s localhost:9100/metrics \| grep -c "^node_"'` | A number in the hundreds |
| 3 | `ssh raspberrypi 'promtool query instant http://localhost:9090 up'` | 3 lines ending in `=> 1` (Prometheus, Pi, Jetson); `=> 0` = down |
| 4 | `ssh raspberrypi 'nc -zv -w 3 $(tailscale ip -4 nvidia-jetson-orin-nx) 9100'` | `succeeded` |
| 5 | `curl -s -m 5 http://$(tailscale ip -4 raspberrypi):9090/-/ready` | `Prometheus Server is Ready.` |

### ❌ Must be refused

| # | Command | Expected |
|---|---|---|
| 6 | `curl -s -m 5 http://raspberrypi.home:9090/-/ready \|\| echo "blocked (timed out)"` | `blocked (timed out)` (not from the home Wi-Fi) |
| 7 | `nc -zv -w 3 nvidia-jetson-orin-nx.home 9100` | `timed out` (IPv4 and IPv6) |
| 8 | `ssh raspberrypi 'nc -zv -w 3 $(hostname -I \| cut -d" " -f1) 9100'` | `Connection refused` (Pi's node_exporter listens on localhost only) |

| | Before (2026-11-21) | After phase 1 (2026-11-21) |
|---|---|---|
| 1 | `inactive` ×3 | `active` ×3 |
| 2 | `0` | `2327` values |
| 3 | `promtool: command not found` | 3 × `=> 1` (Prometheus, Pi, Jetson) |
| 4 | `Connection refused` (path open, nothing listening) | `succeeded` |
| 5 | no answer | `Prometheus Server is Ready.` |
| 6 | blocked | blocked |
| 7 | timed out (IPv4 + IPv6) | timed out (IPv4 + IPv6) |
| 8 | n/a | `Connection refused` |

Right after the install, test 3 can show only the Prometheus line: wait 30 s
(one collection round) and run it again.

### Look at the data

```bash
ssh raspberrypi "promtool query instant http://localhost:9090 'node_hwmon_temp_celsius'"
```

Shows the Pi's temperature sensors (°C). The Jetson reports its sensors as
`node_thermal_zone_temp` instead.

```bash
ssh raspberrypi "promtool query instant http://localhost:9090 '100 * (1 - node_filesystem_avail_bytes{mountpoint=\"/\"} / node_filesystem_size_bytes{mountpoint=\"/\"})'"
```

Shows how full each machine's main disk is (%).

---

## 4. Phase 2: Grafana

### 4.1 Open 3000 on the Pi (firewall)

Keep an SSH session to the Pi open, then:

```bash
ansible-playbook firewall.yml --check --diff -K --limit raspberrypi
ansible-playbook firewall.yml --diff -K --limit raspberrypi
```

**Expected:** the diff shows only rule 8 (`tcp dport 3000`); `failed=0`;
`ssh raspberrypi true` still works from a new terminal.

### 4.2 Install Grafana

```bash
ansible-playbook monitoring.yml --check --diff -K
```

**Expected:** `failed=0`; phases 1 unchanged (`ok`); in the Grafana play, the
first time, several tasks show an error that's **ignored** (repository, package
and `grafana` group don't exist yet in a dry run).

```bash
ansible-playbook monitoring.yml --diff -K
```

**Expected:** `failed=0`, no `...ignoring`. A second dry run reports `changed=0`.

### 4.3 First login: change the admin password

```bash
xdg-open http://$(tailscale ip -4 raspberrypi):3000
```

1. Log in with `admin` / `admin`.
2. Grafana asks for a new password: **set one, don't click Skip.** Save it in
   your password manager.
   Optional: change the username (profile → **Username**). Keep the new name
   out of the repo. The email can stay `admin@localhost`: Grafana sends no mail.
3. **Dashboards** → folder **Lab** → **Node Exporter Full**. At the top, pick
   **Host**: `raspberrypi` or `nvidia-jetson-orin-nx`.
4. **Connections** → **Data sources** → **Prometheus** → **Test** at the bottom:
   "Successfully queried the Prometheus API".

Login is local (users are stored on the Pi in `/var/lib/grafana/grafana.db`),
not through Grafana Cloud. If the browser won't open `http://raspberrypi:3000`
(its "secure DNS" can't resolve MagicDNS names), use the Tailscale IP as above.

### 4.4 Check

| # | Command | Expected |
|---|---|---|
| ✅ 9 | `ssh raspberrypi 'systemctl is-active grafana-server'` | `active` |
| ✅ 10 | `curl -s -m 5 http://$(tailscale ip -4 raspberrypi):3000/api/health` | `"database": "ok"` and the version |
| ❌ 11 | `curl -s -m 5 http://raspberrypi.home:3000/api/health \|\| echo "blocked (timed out)"` | `blocked (timed out)` (not from the home Wi-Fi) |
| ❌ 11b | `curl -4 -s -m 5 http://192.168.0.x:3000/api/health \|\| echo "blocked (timed out)"` (the Pi's home IPv4, from `ssh raspberrypi "hostname -I"`) | `blocked (timed out)`. Needed because `raspberrypi.home` may resolve to IPv6 only, so check 11 alone doesn't test IPv4 |
| ❌ 12 | `curl -s -o /dev/null -w '%{http_code}\n' -H 'Content-Type: application/json' -d '{"user":"admin","password":"admin"}' http://$(tailscale ip -4 raspberrypi):3000/login` | `401` (Grafana's default login no longer works) |
| ❌ 13 | `curl -s -o /dev/null -w '%{http_code}\n' http://$(tailscale ip -4 raspberrypi):3000/api/search` | `401` (nothing visible without login) |

## 5. Rollback

| What | Command |
|---|---|
| Stop Prometheus (data stays) | `ssh raspberrypi 'sudo systemctl disable --now prometheus'` |
| Stop node_exporter on a node | `ssh <node> 'sudo systemctl disable --now prometheus-node-exporter'` |
| Remove completely | `ssh <node> 'sudo apt purge prometheus prometheus-node-exporter'` (data in `/var/lib/prometheus` on the Pi: remove by hand if wanted) |
| Close 9090 on the Pi | Remove rule 7 from `files/firewall/raspberrypi.nft`, re-run `firewall.yml --limit raspberrypi` |
| Stop Grafana | `ssh raspberrypi 'sudo systemctl disable --now grafana-server'` |
| Remove Grafana | `ssh raspberrypi 'sudo apt purge grafana'`, then `sudo rm /etc/apt/sources.list.d/grafana.sources` (data in `/var/lib/grafana`: remove by hand if wanted); close 3000 like 9090 (rule 8) |
| Forgot the Grafana password | On the Pi (leading space keeps it out of shell history): ` sudo grafana cli --homepath /usr/share/grafana --config /etc/grafana/grafana.ini admin reset-admin-password '<new>'`. Resets user ID 1, even if renamed. "Forgot password" on the login page doesn't work (no mail set up) |

## 6. Next phases

| Phase | State |
|---|---|
| 2. Grafana | ✅ Done (section 4) |
| 3. Status page for VPN users | Replaced by the lab site |
| 4. Checks and alerts (blackbox_exporter, Alertmanager: not running) | 📝 Planned |
| 5. Jetson GPU, GPU temperature, power | 📝 Planned |
| Grafana started only on demand | Idea |

Details: [ADR 0008](../adr/0008-monitoring-prometheus-grafana.md).
