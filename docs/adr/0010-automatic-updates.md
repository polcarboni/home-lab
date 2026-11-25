# ADR 0010: Automatic Debian / Ubuntu updates, other sources by hand

- **Status:** Accepted (first automatic runs checked on both hosts 2026-11-25)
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
Foundation, not from Debian. Debian stable and Ubuntu `-updates` are
conservative: their normal updates are reviewed bug fixes. The outside sources
ship new versions.

## Decision

| What | How |
|---|---|
| **Debian / Ubuntu updates** (security + normal: Debian `trixie`, `trixie-updates`, `trixie-security`; Ubuntu `jammy-updates`, `jammy-security`) | Installed **automatically every night** by `unattended-upgrades` |
| **Other sources** (Raspberry Pi kernel and firmware, NVIDIA, Grafana, Docker, ROS) | **By hand**, when the owner chooses, one host at a time, with `ansible/upgrade.yml`: shows what will change, asks, backs up `/etc`, updates, checks |
| NVIDIA packages on the Jetson | Never automatic (not an allowed source). In the by-hand run **held** unless the owner asks for them (`-e include_nvidia=true`), after reading NVIDIA's release notes |
| Reboots | **Never automatic at night.** The host records "reboot required"; the owner reboots while watching it come back (by hand, or `upgrade.yml -e reboot=true`, which waits and re-checks) |
| Notice | node_exporter also reports **pending updates** per source and **reboot required** per host (`prometheus-node-exporter-collectors`); Grafana dashboard "Lab updates" |
| Tailscale | Left as it is: Tailscale's own auto-update stays on |
| Ubuntu Pro / ESM | Not used (owner, 2026-11-21) |

Ansible **sets this up** (`ansible/updates.yml`: packages and config files);
`unattended-upgrades` **runs it** every night from the existing `apt-daily`
timers. Only the Debian / Ubuntu sources are listed by name, so a package from
any other source can't be updated automatically.

First decided as "security only" (2026-11-23 morning); changed the same day to
this middle option, so that normal Debian / Ubuntu bug fixes don't pile up.

## Alternatives considered

| Option | Why not |
|---|---|
| Security updates only automatically | Safe, but the normal Debian / Ubuntu fixes pile up (Pi: 24 in two days) and need frequent by-hand runs |
| Everything automatically, outside sources included | New Grafana, Docker, NVIDIA or Pi kernel versions would change unwatched |
| Raspberry Pi kernel and firmware automatically | A new kernel needs a reboot anyway; the owner chooses when the Pi might not come back |
| Automatic reboot at night | If a host doesn't come back (firewall, network, Jetson boot), it's noticed only later, from away |
| Email notices | Needs a mail account and its password on each host: one more secret to protect |
| Everything by hand (as before) | Security fixes wait for the owner; 33 updates built up on the Pi in two days |
| Locking the NVIDIA packages permanently (`apt-mark hold`) | Not needed for the automatic run (source not allowed); `upgrade.yml` holds them only for its own run |

## Consequences

- Security and bug fixes from Debian / Ubuntu arrive within a day, without the owner.
- More changes happen unwatched than with "security only" (bigger packages,
  sometimes a service restart). `/var/log/unattended-upgrades/` and
  `/var/log/apt/history.log` show what changed and when.
- Some fixes only take effect after a reboot. Reboot required is set after a
  kernel update on both hosts, and after library updates (libc, OpenSSL) only
  on the Jetson: Debian doesn't flag those (no `needrestart`).
- Kernel fixes on the Pi and all NVIDIA updates wait for the by-hand run.
- If `upgrade.yml` is stopped hard (Ctrl+C), the NVIDIA holds can stay in
  place: safe (NVIDIA stays as it is), undone as in the runbook.
- `cloudflared` on the Pi ([ADR 0011](0011-public-website-cloudflare-tunnel.md))
  comes from Cloudflare's own apt source: not automatic, updated by the
  by-hand run like the other outside sources.
