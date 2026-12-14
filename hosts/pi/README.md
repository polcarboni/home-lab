# Raspberry Pi 5

Role: always-on gateway: public website (nginx + Cloudflare Tunnel), lab site
(Caddy), live view, monitoring (Prometheus, Grafana), translate backend.
Notes below are dated; later changes are in the ADRs and runbooks.
OS: Raspberry Pi OS (Debian), kernel 6.18, aarch64.

## Network (2026-11-20)

| Interface | State | Address |
|---|---|---|
| `eth0` | no cable | none |
| `wlan0` | up, default route | home LAN `192.0.2.x/24` (DHCP) + a public IPv6 (`2001:db8::/64`) |
| `tailscale0` | up | `100.64.0.x` |

The Pi is on **Wi-Fi**. It has a public IPv6 address, so whether the internet
can reach it depends on the router's IPv6 firewall. Test from outside
(2026-11-20, laptop on a mobile hotspot, Tailscale down): **inconclusive**, the
hotspot has no IPv6 (`ping -6` → `Network is unreachable`). Not tested further:
the host firewall will drop inbound internet traffic on `wlan0` regardless of
the router, and gets its own negative test.

## Listening services (2026-11-20, `sudo ss -tulnp`)

| Port | Program | Listens on | Status |
|---|---|---|---|
| 22/tcp | `sshd` | all (IPv4 + IPv6) | needed; to be limited by the host firewall |
| 41641/udp | `tailscaled` | all | needed (Tailscale tunnel) |
| other tcp | `tailscaled` | Tailscale address only | needed (Tailscale internal) |
| 5353/udp + random | `avahi-daemon` | all | `.local` names on the home LAN; kept (decided 2026-11-20) |
| 3306/tcp | `mariadbd` | `127.0.0.1` only | personal, not reachable from the network |
| 546/udp | `NetworkManager` | link-local IPv6 | needed (DHCPv6 client) |
| ~~111/tcp+udp~~ | ~~`rpcbind`~~ | ~~all~~ | **masked 2026-11-20** (NFS helper, unused) |

Firewall (before 2026-11-20): only Tailscale's chains (`ts-input`,
`ts-forward`), with `policy accept`. Now: our own table `inet lab`, default drop,
SSH only via `tailscale0` ([runbook](../../docs/runbooks/host-firewall.md)).

## Measurements (2026-11-20, Pi → Jetson, both on the same 5 GHz Wi-Fi)

| | Pi | Jetson |
|---|---|---|
| Wi-Fi signal (`iw dev <if> link`) | −68 dBm (OK, near weak) | −57 dBm (good) |
| Radio bitrate rx / tx | 263 / 195 Mbit/s | 527 / 117 Mbit/s |

| Path | `iperf3` (receiver) | Retransmits | `ping` avg (min–max) |
|---|---|---|---|
| Direct, home LAN | 90.4 Mbit/s | 101 | 168 ms (6–432), power save on |
| Through Tailscale (`100.64.0.x`) | 80.8 Mbit/s (≈ −10 %) | 73 | `tailscale ping`: 140 ms, direct path (no relay) |
| Direct, power save **off** | | | **35 ms (3–100)**; `tailscale ping` 4 ms |

Findings:
- Wi-Fi power save caused most of the delay spikes; turned off on both nodes (see Changes).
- The Pi is the weaker Wi-Fi link; a cable would help its gateway role.
- **Name resolution:** on the Pi, `nvidia-jetson-orin-nx` resolves through the
  home router (`.home`, the Jetson's public IPv6), not Tailscale MagicDNS
  (`tailscale status`: "/etc/resolv.conf overwritten"). Traffic by name skips the
  VPN. *Later: the DNS step was dropped; the Pi's services reach the Jetson by its
  Tailscale address, filled in by Ansible during the run.*
- Pending package updates: 304 (Pi), 552 (Jetson).

## Changes

| Date | Change | Rollback |
|---|---|---|
| 2026-11-20 | Admin UID/GID 1001 → 1000 | see `docs/runbooks/user-management.md` (admin UID) |
| 2026-11-20 | `rpcbind.service` + `rpcbind.socket` masked (`systemctl mask --now`). Check: no listener on 111; `nc -zv raspberrypi 111` refused, port 22 succeeds | `sudo systemctl unmask rpcbind.service rpcbind.socket && sudo systemctl enable --now rpcbind.socket rpcbind.service` |
| 2026-11-20 | Wi-Fi power save off: `iw dev wlan0 set power_save off` (now) + `nmcli connection modify "<wifi>" 802-11-wireless.powersave 2` (persistent). Check after next reboot: `iw dev wlan0 get power_save` → off | `sudo nmcli connection modify "<wifi>" 802-11-wireless.powersave 0` |
| 2026-11-20 | Host firewall: table `inet lab` via `ansible/firewall.yml` (`lab-firewall.service`). Tests: SSH via Tailscale OK, via Wi-Fi timed out, port 111 timed out; back after reboot | `sudo systemctl disable --now lab-firewall` |
| 2026-11-21 | Catch-up update: `apt full-upgrade` (2026-11-20), ~305 packages, kernel 6.18.39 → 6.18.60. Backup `~/etc-before-2026-11-20.tgz`; rebooted 2026-11-21. After: `dpkg --audit` clean, firewall/tailscaled/ssh active; Ansible `--check` changed=0 | Old kernel 6.18.39 still installed (boot it from the boot media); config from the `/etc` backup |

| 2026-11-21 | Tailscale tag `tag:gateway` (admin console) + tailnet access policy ([ADR 0007](../../docs/adr/0007-tailscale-access-policy.md)). Others reach only `:22` and `:443`; this node can't start connections to other tailnet devices (no rule yet). Owner SSH checked OK; admin login fixed the same day (ADR 0007, Applied) | Paste the previous policy back in the admin console ([runbook](../../docs/runbooks/tailscale-access-policy.md), section 2) |
| 2026-11-21 | Monitoring phase 1 (`ansible/monitoring.yml`, ADR 0008): `prometheus` + `prometheus-node-exporter` (localhost only), no recommended extras; data in `/var/lib/prometheus`, 30 days / 2 GB. Firewall rule 7: `9090` on `tailscale0`. All runbook checks passed, second run changed=0 | `sudo systemctl disable --now prometheus prometheus-node-exporter`; remove: `sudo apt purge prometheus promtool prometheus-node-exporter`; firewall: remove rule 7, re-run `firewall.yml` |
| 2026-11-23 | Automatic updates (`ansible/updates.yml`, [ADR 0010](../../docs/adr/0010-automatic-updates.md)): `unattended-upgrades` every night from Debian `trixie`, `trixie-updates`, `trixie-security` only; no reboot, no removals. `prometheus-node-exporter-collectors` (apt timer): pending updates + reboot required in Grafana "Lab updates". First by-hand run with `ansible/upgrade.yml`: 35 packages (MariaDB 11.8.9, sudo, Kerberos, `rpi-eeprom` 28.38, ...), 0 removed, backup `/root/etc-before-2026-11-23.tgz`; after: `dpkg --audit` clean, ssh/tailscaled/lab-firewall/mariadb active, 0 pending, no reboot required | `sudo rm /etc/apt/apt.conf.d/20auto-upgrades /etc/apt/apt.conf.d/52lab-unattended-upgrades`; `sudo apt purge unattended-upgrades prometheus-node-exporter-collectors`; packages: no one-step undo ([runbook](../../docs/runbooks/updates.md), section 7) |
| 2026-11-25 | Autologin off. Raspberry Pi OS had set it up for the old install user (deleted), so `getty@tty1` failed and restarted every 5 s (~65 000 times, flooding the journal). Removed `getty@tty1.service.d/autologin.conf`; commented `autologin-user=` in `/etc/lightdm/lightdm.conf` (applies at next boot). Kept so by `site.yml`. Checks: getty `active (running)`, no restarts in the journal; `--check` changed=0 | Backups `~/autologin.conf.bak`, `~/lightdm.conf.bak`: copy back, `sudo systemctl daemon-reload && sudo systemctl restart getty@tty1` |

📝 To do: move "services turned off" (rpcbind masked, Wi-Fi power save off) into
Ansible, so a rebuilt Pi stays the same.
