# NVIDIA Jetson Orin NX 16 GB

Role: AI/ML (LLM inference, GPU containers, video translation).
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

For the host firewall: choose legacy vs nftables, and keep Docker's rules
working (`DOCKER-USER` chain).

## Changes

| Date | Change | Rollback |
|---|---|---|
| 2026-11-20 | `rpcbind.service` + `rpcbind.socket` masked (`systemctl mask --now`). Check: no listener on 111; `nc -zv nvidia-jetson-orin-nx 111` refused, port 22 succeeds | `sudo systemctl unmask rpcbind.service rpcbind.socket && sudo systemctl enable --now rpcbind.socket rpcbind.service` |

To do: move "services turned off" into Ansible so a rebuilt Jetson stays the same.
