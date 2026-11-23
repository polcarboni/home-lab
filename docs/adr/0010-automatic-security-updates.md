# ADR 0010: Automatic security updates, other updates by hand

- **Status:** Proposed
- **Date:** 2026-11-23

## Context

Nothing updates the lab machines by itself. After the catch-up update of
2026-11-21, the Pi had 33 pending updates again two days later; the Jetson had 0.
Security fixes should not wait until the owner remembers.

Facts (checked 2026-11-23):

| | Pi | Jetson |
|---|---|---|
| OS | Raspberry Pi OS, Debian 13 "trixie" | Ubuntu 22.04 "jammy" (NVIDIA Jetson Linux R36.5.2) |
| `unattended-upgrades` | not installed | not installed |
| Package sources | Debian (`trixie`, `-updates`, `-security`), Raspberry Pi Foundation (kernel, firmware), Grafana | Ubuntu (`jammy`, `-updates`, `-security`, `-backports`), **Nvidia** (`r36.5`: kernel, bootloader, CUDA, L4T), ROS |
| Tailscale | updates itself (`AutoUpdate` check + apply on) | same |
| Held packages | none | none |

The Jetson's NVIDIA packages can break the boot or the GPU if they change
without care. The Pi's kernel and firmware come from the Raspberry Pi
Foundation, not from Debian.

## Decision

| What | How |
|---|---|
| **Security updates** | Installed **automatically every night** by `unattended-upgrades`, from the **Debian / Ubuntu security source only** |
| Everything else (normal updates, Raspberry Pi kernel and firmware, NVIDIA, Grafana, Docker, ROS) | **By hand**, when the owner chooses, one host at a time, with an Ansible playbook |
| NVIDIA packages on the Jetson | Never automatic (not in the allowed sources). By hand only on purpose, after reading NVIDIA's release notes |
| Reboots | **Never automatic.** The host records "reboot required"; the owner reboots while watching it come back (SSH, firewall, Tailscale) |
| Notice | node_exporter also reports **pending updates** and **reboot required** per host (`prometheus-node-exporter-collectors`); shown in Grafana |
| Tailscale | Left as it is: Tailscale's own auto-update stays on |
| Ubuntu Pro / ESM | Not used (owner, 2026-11-21) |

Ansible **sets this up** (packages and config files, in the repo);
`unattended-upgrades` **runs it** every night from the existing `apt-daily`
timers. Only the security source is listed by name, so a package from any
other source can't be updated automatically, without locking packages
(`apt-mark hold`).

## Alternatives considered

| Option | Why not |
|---|---|
| Security + normal updates automatically | More changes happen unwatched; normal updates can wait for the next by-hand run |
| Raspberry Pi kernel and firmware automatically | A new kernel needs a reboot anyway; the owner chooses when the Pi might not come back |
| Automatic reboot at night | If a host doesn't come back (firewall, network, Jetson boot), it's noticed only later, from away |
| Email notices | Needs a mail account and its password on each host: one more secret to protect |
| Everything by hand (as today) | Security fixes wait for the owner; 33 updates built up on the Pi in two days |
| Locking the NVIDIA packages (`apt-mark hold`) | Not needed for automatic updates (source not allowed); a hold would also block the by-hand updates |

## Consequences

- Security fixes arrive within a day, without the owner.
- Some security fixes only take effect after a reboot (libc, OpenSSL in running
  services, kernel): until the owner reboots, Grafana shows "reboot required".
- Normal updates still pile up between by-hand runs (Pi: about 30 in two days).
- A security update can still break something; `/var/log/unattended-upgrades/`
  and `/var/log/apt/history.log` show what changed and when.
- Kernel security fixes on the Pi wait for the by-hand run.

**To check while applying:** whether Debian on the Pi creates
`/run/reboot-required` after updates (Ubuntu does). If not, the "reboot
required" notice on the Pi needs another source (for example `needrestart`).
