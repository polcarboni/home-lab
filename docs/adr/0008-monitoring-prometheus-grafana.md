# ADR 0008: Monitoring with Prometheus and Grafana on the Pi

- **Status:** Accepted. Phases 1 and 2 applied 2026-11-21; phase 3 replaced by the
  lab site; phases 4 and 5 📝 planned (see Phases).
- **Date:** 2026-11-21

## Context

Nothing watches the lab today. If the Jetson stops, overheats or runs out of
disk, nobody notices until something fails. The
[gateway plan](../plans/pi-gateway-and-translation-service.md) (Step 5) asks
for health checks, a dashboard, alerts, and the data for a status page.

Facts (2026-11-21):

| | Pi | Jetson |
|---|---|---|
| System | Debian 13 (trixie), 8 GB RAM | Ubuntu 22.04, 16 GB RAM |
| Disk | 58 GB **SD card** | 233 GB |
| Docker | none | installed |
| In apt | Prometheus 2.53, node_exporter 1.9, blackbox 0.26, Alertmanager 0.28 | node_exporter 1.3 |
| GPU stats | n/a | `jtop` / `tegrastats` installed |

The network is ready: the Tailscale policy lets the Pi reach the Jetson on
`tcp:9100` and the Jetson's host firewall accepts it on `tailscale0`
([ADR 0007](0007-tailscale-access-policy.md)).

## Decision

**Prometheus + Grafana**, running on the **Pi** (always on, the lab's
infrastructure node), installed from **apt with Ansible** (`ansible/monitoring.yml`).

| Part | Where | Job |
|---|---|---|
| node_exporter | Every lab node | Reports CPU, memory, disk, temperature, network |
| Prometheus | Pi | Collects every 30 s, keeps **30 days** (max **2 GB**) |
| Grafana | Pi | Dashboards (phase 2) |
| blackbox_exporter + Alertmanager | Pi | Up/down checks, alerts (phase 4) |

**Who sees what**

| Who | Sees | How |
|---|---|---|
| Owner | Everything: Prometheus (`9090`), all Grafana dashboards | Tailscale only; the policy gives these ports to the admin only |
| VPN users (level 2) | **One read-only "Lab status" page**: each machine up/down, load, temperature, later "Jetson free / busy" | `https://` on the Pi's `443` (phase 3), Grafana anonymous viewer limited to that page |
| Outside the VPN | **Nothing**, also after the domain is bought | The domain only gives the name and a trusted certificate; the name resolves only inside the VPN, and `443` is never opened to the internet ([ADR 0006](0006-access-levels.md)) |

**Phases**

| Phase | What |
|---|---|
| 1 | node_exporter on Pi + Jetson, Prometheus on the Pi |
| 2 | Grafana: owner dashboards + the "Lab status" dashboard |
| 3 | Status page for VPN users on `https://` `443` (needs HTTPS: domain + Let's Encrypt DNS-01). *Replaced by the lab site: live view and graphs from Prometheus ([ADR 0016](0016-vpn-only-lab-site.md), [ADR 0018](0018-live-view-graphs.md)). Grafana stays, owner only.* 📝 *Idea: start Grafana only when someone opens it (systemd socket in front of it; first load ~5–10 s). Prometheus keeps running, so no data is lost* |
| 4 | 📝 blackbox checks, Alertmanager, alert channel (decided then), "Pi is alive" signal. Also alerts for critical situations, for example: the Jetson unreachable for 5 minutes, or the Pi's SD card over 90 % full |
| 5 | 📝 Jetson GPU stats (from `jtop`). *The live view shows them live, not in Prometheus* |

**Details**

- node_exporter on the Pi listens on **localhost only** (Prometheus is local).
- On the Jetson it listens on `9100`; the host firewall accepts it only on
  `tailscale0`, and the Tailscale policy only from the Pi.
- Scrape targets use **Tailscale addresses looked up at deploy time**
  (`tailscale ip -4`), so no address or tailnet name is in the repo. The Pi
  resolves names through the home router, not MagicDNS, so plain names would
  go over the Wi-Fi, where the Jetson's firewall drops them.
- Laptop: not monitored (not always on).

## Alternatives considered

| Option | Why not |
|---|---|
| Uptime Kuma | Up/down checks and a nice status page, but no machine stats and no data for the translation app |
| Netdata | Detailed live stats, but per-machine and heavier; less standard for alerting and queries |
| Beszel | Simple and light, but basic; little to learn or show |
| Docker on the Pi | Adds a root daemon, separate image updates, and published ports **skip the host firewall** (ADR 0007). Debian's packages are enough and get updates with `apt` |
| Tailscale certificate (`tailscale cert`) for the status page | Works without a domain, but certificates are logged publicly: **the tailnet name would become public** |

## Consequences

**Positive**

- One system feeds the owner's dashboards, the visitors' status page and,
  later, the translation app ("Jetson busy?").
- Same tools as in most companies (metrics, PromQL, alert rules).
- Rebuilt from the repo with one playbook; updates come with `apt`.

**Negative / accepted**

- **Who watches the Pi?** If the Pi is down, monitoring is down and nobody is
  told. Phase 4 adds an "I'm alive" signal to an outside service that alerts
  when it stops.
- **SD card wear:** Prometheus writes all the time. For 2 machines every 30 s
  it's a few MB a day; retention is limited (30 days / 2 GB). A USB SSD for
  the Pi is a later option.
- Debian's versions are a bit older than upstream (e.g. Prometheus 2.53, not
  3.x); enough for this lab, with security fixes from Debian.
- Prometheus (`9090`) has no login; it relies on the Tailscale policy
  (admin only) and the host firewall (`tailscale0` only).

## Applied

**Phase 1 (2026-11-21):** node_exporter on the Pi (localhost only) and the
Jetson, Prometheus on the Pi. All 8 checks of the
[runbook](../runbooks/monitoring.md) passed (section 3); second run
`changed=0`. Packages are installed **without apt's "recommended" extras**:
with them, apt pulled in `smartmontools`, `ipmitool`, `openipmi`, `nvme-cli`
(services with nothing to watch here). `promtool` is a separate package on
Debian and is installed explicitly.

First data: root disk used Pi 27 % (SD card), Jetson 45 % (NVMe); Pi
temperature ~55 °C. The Jetson has no `hwmon` temperatures; its sensors are in
`node_thermal_zone_temp` (used in phase 2 / 5).

**Phase 2 (2026-11-21, checked 2026-11-23):** Grafana 13.3.1 on the Pi with the
Prometheus data source and the "Node Exporter Full" dashboard (folder "Lab"),
both read-only (set up by Ansible). All checks of the
[runbook](../runbooks/monitoring.md) passed (section 4.4): both hosts show data;
the default `admin` / `admin` login and anonymous API access are refused
(`401`); port 3000 answers only through the VPN, not on the home LAN over
IPv4 or IPv6. Login is local (no Grafana Cloud account). The Jetson's GPU and
power are not in Grafana yet (phase 5).

