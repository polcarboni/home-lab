# NVIDIA Jetson Orin NX 16 GB

Role: AI/ML (GPU containers, the translator API for the video translation).
Notes below are dated; later changes are in the ADRs and runbooks.
OS: NVIDIA Jetson Linux (Ubuntu based). Docker installed.

## Network (2026-11-20)

| Interface | State | Address / meaning |
|---|---|---|
| `enP8p1s0` | no cable | Ethernet |
| `wlP1p1s0` | up, default route | home LAN `192.0.2.x/24` (DHCP) + public IPv6 (`2001:db8::/64`, one stable and one temporary "privacy" address) |
| `tailscale0` | up | `100.64.0.x`; no Tailscale IPv6 address (see firewall) |
| `docker0` | down (no containers) | `172.17.0.1/16`, Docker's container network |
| `l4tbr0`, `usb0`, `usb1` | down | NVIDIA USB device-mode network (`192.168.55.1` when a USB cable is plugged in) |
| `can0` | down | CAN bus, unused |

The Jetson is on **Wi-Fi** and has public IPv6 addresses, like the Pi.

## Listening services (2026-11-20, `sudo ss -tulnp`)

| Port | Program | Listens on | Status |
|---|---|---|---|
| 22/tcp | `sshd` | all (IPv4 + IPv6) | needed; to be limited by the host firewall |
| 41641/udp | `tailscaled` | all | needed (Tailscale tunnel) |
| other tcp | `tailscaled` | Tailscale address only | needed (Tailscale internal) |
| 53 | `systemd-resolved` | `127.0.0.53` only | local DNS stub |
| 5353/udp + random | `avahi-daemon` | all | `.local` names on the home LAN; kept |
| 546/udp | `NetworkManager` | link-local IPv6 | needed (DHCPv6 client) |
| ~~111/tcp+udp~~ | ~~`rpcbind`~~ | ~~all~~ | **masked 2026-11-20** (NFS helper, unused) |

## Firewall (2026-11-20)

The Jetson uses **iptables-legacy** (`iptables v1.8.7 (legacy)`), not nftables:
`nft list ruleset` is empty, the rules are shown by `iptables -S`.

| Table | Content |
|---|---|
| IPv4 filter | `INPUT` policy accept; Tailscale's `ts-input` (accept everything from `tailscale0`); `FORWARD` policy drop + Docker chains |
| IPv6 filter | policy accept, only empty Docker chains; **no Tailscale rules** |
| IPv4 nat | Docker `MASQUERADE` for `172.17.0.0/16`; Tailscale `ts-postrouting` |

`tailscale status` health warning: the kernel has no `connmark` match, so
Tailscale can't add its connmark rule. Only needed for exit-node / subnet-router
use; normal tailnet access works.

Host firewall since 2026-11-20: iptables-legacy, chain `LAB-INPUT` in the mangle
table (the kernel lacks the nftables add-ons). Docker's and Tailscale's rules are
untouched. See the [runbook](../../docs/runbooks/host-firewall.md#8-jetson-the-iptables-legacy-variant).

## Measurements

Pi ↔ Jetson speed and delay (2026-11-20): see [the Pi notes](../pi/README.md#measurements-2026-11-20-pi--jetson-both-on-the-same-5-ghz-wi-fi).
Wi-Fi signal −57 dBm (good), 5 GHz.

## Changes

| Date | Change | Rollback |
|---|---|---|
| 2026-11-20 | `rpcbind.service` + `rpcbind.socket` masked (`systemctl mask --now`). Check: no listener on 111; `nc -zv nvidia-jetson-orin-nx 111` refused, port 22 succeeds | `sudo systemctl unmask rpcbind.service rpcbind.socket && sudo systemctl enable --now rpcbind.socket rpcbind.service` |
| 2026-11-20 | Wi-Fi power save off: `iw dev wlP1p1s0 set power_save off` (now) + `nmcli connection modify "<wifi>" 802-11-wireless.powersave 2` (persistent). Check after next reboot: `iw dev wlP1p1s0 get power_save` → off | `sudo nmcli connection modify "<wifi>" 802-11-wireless.powersave 0` |
| 2026-11-20 | Host firewall: `LAB-INPUT` (mangle) via `ansible/firewall.yml` (`lab-firewall.service`). Tests: SSH via Tailscale OK, via Wi-Fi timed out, port 111 via Tailscale timed out; still after reboot and after `systemctl restart tailscaled`; second run changed=0 | `sudo systemctl disable --now lab-firewall` |
| 2026-11-21 | Catch-up update: `apt full-upgrade`, 552 packages (Ubuntu, Docker 29.7→29.10, openssh-server), no NVIDIA L4T/CUDA packages, kernel unchanged (5.15.199-tegra). Backup `~/etc-before-2026-11-21.tgz`; reboot for libc6/network-manager. After: `dpkg --audit` clean, `allowgroups ssh-users`, firewall/tailscaled/ssh/docker active, `LAB-INPUT` hooked, power save off; Ansible `--check` changed=0 | No one-step undo; restore config from the `/etc` backup, finish a broken run with `sudo dpkg --configure -a` |

| 2026-11-21 | Tailscale tag `tag:gpu` (admin console) + tailnet access policy ([ADR 0007](../../docs/adr/0007-tailscale-access-policy.md)). Others reach only `:22`; this node can't start connections to other tailnet devices (no rule yet). Owner SSH checked OK; admin login fixed the same day (ADR 0007, Applied) | Paste the previous policy back in the admin console ([runbook](../../docs/runbooks/tailscale-access-policy.md), section 2) |
| 2026-11-21 | Ports `8000` (translation API) and `9100` (node_exporter) opened on `tailscale0` (`ansible/firewall.yml`), ahead of the services; Tailscale policy lets only the Pi (`tag:gateway`) reach them ([ADR 0007](../../docs/adr/0007-tailscale-access-policy.md)). Tests: from the Pi `8000` refused (= reached, nothing listening), Pi → `22` timed out; from the laptop via Tailscale refused, via home Wi-Fi timed out | Remove the two lines from `ansible/files/firewall/nvidia-jetson-orin-nx.rules.v4`/`.v6`, re-run `firewall.yml --limit nvidia-jetson-orin-nx`; remove the grant in the policy |
| 2026-11-21 | Monitoring phase 1 (`ansible/monitoring.yml`, ADR 0008): `prometheus-node-exporter` on `:9100` (firewall: `tailscale0` only; policy: Pi only), no recommended extras. Scraped by the Pi: UP | `sudo systemctl disable --now prometheus-node-exporter`; remove: `sudo apt purge prometheus-node-exporter` |
| 2026-11-23 | Automatic updates (`ansible/updates.yml`, [ADR 0010](../../docs/adr/0010-automatic-updates.md)): `unattended-upgrades` every night from Ubuntu `jammy-updates`, `jammy-security` only (not NVIDIA, ROS, Docker); no reboot, no removals. `prometheus-node-exporter-collectors` (apt timer; NVMe timer turned off): pending updates + reboot required in Grafana "Lab updates". `ansible/upgrade.yml --check`: 0 pending, checks OK | `sudo rm /etc/apt/apt.conf.d/20auto-upgrades /etc/apt/apt.conf.d/52lab-unattended-upgrades`; `sudo apt purge unattended-upgrades prometheus-node-exporter-collectors` |

📝 To do: move "services turned off" (rpcbind masked, Wi-Fi power save off) into
Ansible, so a rebuilt Jetson stays the same.
