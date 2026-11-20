# Raspberry Pi 5

Role: always-on infrastructure (future gateway, DNS, reverse proxy, monitoring).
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

Firewall: none of our own yet; only Tailscale's chains (`ts-input`,
`ts-forward`), with `policy accept`. Every tailnet device can reach every port.

## Changes

| Date | Change | Rollback |
|---|---|---|
| 2026-11-20 | Admin UID/GID 1001 → 1000 | see `docs/runbooks/user-management.md` (admin UID) |
| 2026-11-20 | `rpcbind.service` + `rpcbind.socket` masked (`systemctl mask --now`). Check: no listener on 111; `nc -zv raspberrypi 111` refused, port 22 succeeds | `sudo systemctl unmask rpcbind.service rpcbind.socket && sudo systemctl enable --now rpcbind.socket rpcbind.service` |

To do: move "services turned off" into Ansible so a rebuilt Pi stays the same.
