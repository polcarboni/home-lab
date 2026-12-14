# home-lab

Personal home lab for remote working, self-hosted services and a portfolio of
sysadmin and data/AI/ML work. A place to learn, hands-on, how access and user
control, VPNs and web hosting work, and to show my interests and software
projects.

More about the project, and about me: [polcarboni.dev/projects/home-lab](https://polcarboni.dev/projects/home-lab/).

## Overview

### Architecture

Three small computers at home work together as one private network, run with
the same practices as production systems: access levels, configuration as
code, decision records and runbooks.

| Node | Role |
|---|---|
| HP ProBook 450 G7 | Control node: Ansible, builds and deploys |
| Jetson Orin NX 16 GB | AI/ML: GPU containers, AI-based translation service |
| Raspberry Pi 5 | Always-on gateway: reverse proxy (nginx, Caddy), website + Cloudflare Tunnel, lab site, monitoring |

### Access

Access to the services and the machines comes in three levels; each level
needs the one before it.

| Level | Who | What they can reach | How they get in |
|---|---|---|---|
| **1. Public** | anyone on the internet | the website `polcarboni.dev` and its public pages (videos, translate demo) | a browser |
| **2. VPN** | invited people | the lab site `lab.polcarboni.dev`: live usage, graphs, users page | invitation to the lab's private network (Tailscale) |
| **3. SSH** | invited people with an account | a terminal on the lab computers, with the rights of their role | Linux account + SSH key, managed with Ansible |

The Raspberry Pi is the only front door for web pages: every request goes to
it first, and the other machines do the heavy work behind it. Nothing in the
house is open to the internet: the public level reaches the Pi through a
Cloudflare Tunnel, which only connects outwards
([ADR 0011](docs/adr/0011-public-website-cloudflare-tunnel.md)). All
accounts, firewall rules and permissions are defined in this repository and
applied with Ansible
([ADR 0006](docs/adr/0006-access-levels.md)).

- **Want to join?** [Joining the lab](docs/runbooks/joining-the-lab.md)
  (Windows and Linux) or [from a phone](docs/runbooks/joining-the-lab-phone.md).
- **Owner:** [give, check and remove access](docs/runbooks/access-levels.md).

## Services
| Service | Runs on | Address | Who can reach it | Docs |
|---|---|---|---|---|
| Grafana: dashboards | Pi | `http://raspberrypi:3000` | Owner (login required) | [Monitoring runbook](docs/runbooks/monitoring.md) |
| Prometheus: stats, 30 days | Pi | `http://raspberrypi:9090` | Owner | [Monitoring runbook](docs/runbooks/monitoring.md) |
| Live view page | Pi | `https://lab.polcarboni.dev/live-view/` (through the lab site; starts on demand; `/` is the lab site's home page). `web.py` listens on `127.0.0.1:8090` only | VPN users (level 2) | [Live view runbook](docs/runbooks/live-view.md) |
| Lab users page: the Linux accounts of each machine | Pi (same `web.py` as the live view; accounts from `users-snapshot.yml`) | `https://lab.polcarboni.dev/users/` | Role from the Tailscale policy: admins see everything and send change requests (applied by the owner with Ansible), members a reduced view, no role = 403 | [Lab users runbook](docs/runbooks/lab-users.md), [ADR 0019](docs/adr/0019-lab-users-page.md) |
| Lab site (Caddy, HTTPS) | Pi | `https://lab.polcarboni.dev` (Tailscale IP only, `443`; split DNS in the Tailscale console for members) | VPN users (level 2) | [Lab site runbook](docs/runbooks/lab-site.md) |
| Website (nginx + Cloudflare Tunnel) | Pi | **Public:** `https://polcarboni.dev` (nginx on `127.0.0.1:8080`, tunnel outgoing only; the site itself is a separate, private project) | Everyone (level 1) | [Website runbook](docs/runbooks/website.md), [ADR 0015](docs/adr/0015-website-from-private-repo.md) |
| pol-tube list builder: newest videos of chosen channels | Pi (`tube-build.timer`, 07:00 / 18:00, system user `tube`) | Writes `videos.json`; **Public:** served at `https://polcarboni.dev/projects/youtube-tools/tube/videos.json` | Everyone (level 1, read only) | [Website runbook §6](docs/runbooks/website.md), [services/tube](services/tube/README.md), [ADR 0012](docs/adr/0012-public-tube-page.md) |
| node_exporter: machine stats | Pi, Jetson | `9100` | The Pi's Prometheus only | [Monitoring runbook](docs/runbooks/monitoring.md) |
| Live view agents | Pi, Jetson | `9101` | The Pi's live view only | [Live view runbook](docs/runbooks/live-view.md) |
| SSH | Pi, Jetson | `ssh raspberrypi`, `ssh nvidia-jetson-orin-nx` | Users with an account (level 3) | [SSH runbook](docs/runbooks/ssh-access.md) |
| Translate backend (`translate-web`): dubs the first 30 s of a YouTube video; the only caller of the translator API | Pi (`127.0.0.1:8095`) | **Public:** `https://polcarboni.dev/translate/api/` (same nginx and tunnel) | Everyone (level 1) | [Translate page runbook](docs/runbooks/translate-page.md), [ADR 0014](docs/adr/0014-public-translate-page.md) |
| Translator API: dubs a video, one job at a time; wraps [youtube-translator](https://github.com/polcarboni/youtube-translator) (📝 to do: build from its latest GitHub release; today from a local release image) | Jetson (container) | Tailscale address `:8000`, API key required | The Pi's translate backend; owner's devices with the key | [Translator API runbook](docs/runbooks/translator-api.md), [ADR 0013](docs/adr/0013-translator-api.md) |

Everything above except the **Public** rows is reachable only through
Tailscale: the host firewalls accept these ports on `tailscale0` only, and the
Tailscale policy decides who may connect. None of them can be reached from the
home LAN or the internet (checked for Grafana over IPv4 and IPv6). The Public
rows come in only through the Cloudflare Tunnel; nginx listens on `127.0.0.1`,
no port is open. A new or removed service updates this table.

The pages that use the pol-tube and translate backends belong to the website
project: [polcarboni.dev/projects/youtube-tools](https://polcarboni.dev/projects/youtube-tools/).

## Access & security
- **Network:** all nodes are connected over Tailscale; no ports are exposed to the
  internet ([ADR 0001](docs/adr/0001-tailscale-for-remote-access.md)). Other people
  join by invitation to the tailnet
  ([ADR 0004](docs/adr/0004-access-for-others-via-tailnet-invite.md)). A Tailscale
  access policy lets them reach only the Pi's web port and SSH; Linux decides who
  logs in ([ADR 0007](docs/adr/0007-tailscale-access-policy.md),
  [runbook](docs/runbooks/tailscale-access-policy.md)).
- **SSH:** key-only (Ed25519), no password or root login
  ([ADR 0002](docs/adr/0002-ssh-key-only-authentication.md)). Done on the
  Raspberry Pi and the Jetson.
- **Host firewall:** default drop (nftables on the Pi, iptables-legacy on the
  Jetson); SSH only through Tailscale, never from the home Wi-Fi or the internet
  ([ADR 0005](docs/adr/0005-host-firewall-nftables.md),
  [runbook](docs/runbooks/host-firewall.md)). Applied on the Pi and the Jetson.
- **Users & groups:** managed with Ansible from one list; SSH access by group
  (`AllowGroups ssh-users`), roles admin / member / guest
  ([ADR 0003](docs/adr/0003-central-user-management-ansible.md)). CPU and
  memory limits per user and machine; admins ask for changes on the users
  page, the owner applies them with Ansible
  ([ADR 0019](docs/adr/0019-lab-users-page.md)).

## Runbooks
How to apply, verify, roll back and recover, in [docs/runbooks](docs/runbooks/).

| Area | Runbook | What |
|---|---|---|
| Access | [Joining the lab](docs/runbooks/joining-the-lab.md), [from a phone](docs/runbooks/joining-the-lab-phone.md) | For new users: join the VPN and, if offered, set up SSH |
| Access | [Access levels](docs/runbooks/access-levels.md) | Give, check and remove each level of access |
| Access | [SSH access](docs/runbooks/ssh-access.md) | Keys, no passwords, add or revoke keys, recover from a lockout |
| Access | [User management](docs/runbooks/user-management.md) | Add, test and remove users with Ansible |
| Access | [Tailscale policy](docs/runbooks/tailscale-access-policy.md) | Apply, test and roll back the tailnet access policy |
| Security | [Host firewall](docs/runbooks/host-firewall.md) | Default-drop firewall on the Pi and the Jetson |
| Operations | [Updates](docs/runbooks/updates.md) | Automatic Debian / Ubuntu updates, updates by hand, reboots |
| Operations | [Monitoring](docs/runbooks/monitoring.md) | Install and check Prometheus and Grafana |
| Lab site | [Lab site](docs/runbooks/lab-site.md) | `lab.polcarboni.dev`, VPN only (Caddy, certificate) |
| Lab site | [Live view](docs/runbooks/live-view.md) | Install, update and add machines to the live usage view |
| Lab site | [Lab users](docs/runbooks/lab-users.md) | Users page, change requests, per-user limits |
| Public | [Website](docs/runbooks/website.md) | nginx, Cloudflare Tunnel, security headers, pol-tube list builder |
| Public | [Translate backend](docs/runbooks/translate-page.md), [translator API](docs/runbooks/translator-api.md) | The translate backend on the Pi and the GPU service on the Jetson |

## Layout
- `ansible/`: configuration as code, one playbook per area ([overview](ansible/README.md))
- `docs/`: ADRs (`adr/`), runbooks (`runbooks/`), portfolio write-ups (`portfolio/`), ideas and plans (`plans/`)
- `hosts/`: per-node notes (Pi, Jetson)
- `services/`: code of the services the lab runs (live view, translator API, translate backend, pol-tube)
- `tailscale/`: tailnet access policy (redacted)
- `scripts/`: helper scripts

## Decisions
| ADR | Title |
|---|---|
| [0001](docs/adr/0001-tailscale-for-remote-access.md) | Use Tailscale for remote access |
| [0002](docs/adr/0002-ssh-key-only-authentication.md) | Key-only SSH authentication |
| [0003](docs/adr/0003-central-user-management-ansible.md) | Central user and group management with Ansible |
| [0004](docs/adr/0004-access-for-others-via-tailnet-invite.md) | Other people join by invitation to the tailnet |
| [0005](docs/adr/0005-host-firewall-nftables.md) | Host firewall with nftables, default drop |
| [0006](docs/adr/0006-access-levels.md) | Three access levels: public, VPN, SSH |
| [0007](docs/adr/0007-tailscale-access-policy.md) | Tailscale access policy: ports by level, SSH open to the tailnet |
| [0008](docs/adr/0008-monitoring-prometheus-grafana.md) | Monitoring with Prometheus and Grafana on the Pi |
| [0009](docs/adr/0009-live-view.md) | Live view: on-demand live usage of the lab machines |
| [0010](docs/adr/0010-automatic-updates.md) | Automatic Debian / Ubuntu updates, other sources by hand |
| [0011](docs/adr/0011-public-website-cloudflare-tunnel.md) | Public website on the Pi through a Cloudflare Tunnel |
| [0012](docs/adr/0012-public-tube-page.md) | pol-tube list builder and public page |
| [0013](docs/adr/0013-translator-api.md) | Translator API on the Jetson |
| [0014](docs/adr/0014-public-translate-page.md) | Public translate backend |
| [0015](docs/adr/0015-website-from-private-repo.md) | Website deployed from its private repository (moved to the website's repo) |
| [0016](docs/adr/0016-vpn-only-lab-site.md) | VPN-only lab site at lab.polcarboni.dev |
| [0017](docs/adr/0017-live-view-agent-fixed-user.md) | Live view agent runs as a fixed system user |
| [0018](docs/adr/0018-live-view-graphs.md) | Graphs in the live view, from Prometheus history |
| [0019](docs/adr/0019-lab-users-page.md) | Lab users page: Linux accounts, access by Tailscale role |
| [0020](docs/adr/0020-live-view-process-actions.md) | Process and service actions from the live view, admins only (⏸ On hold) |

## Portfolio
Write-ups with real command output: see [docs/portfolio](docs/portfolio/README.md).

## Status
| | What |
|---|---|
| ✅ Done | Key-only SSH; users, roles and per-user limits with Ansible; host firewalls; Tailscale access policy; nightly updates; public website through a Cloudflare Tunnel; VPN-only lab site with live view, graphs and users page; translator API and translate backend; pol-tube list builder |
| 🟡 Partly done | Monitoring: Prometheus and Grafana work; alerts and the Jetson's GPU history are not built ([ADR 0008](docs/adr/0008-monitoring-prometheus-grafana.md)). Security review: area 1 (web headers) done, areas 2–5 open ([plan](docs/plans/security-review.md)). Translate backend: public, but the safeguards for wider use (rights notice, bot check, lasting waiting line) are not built ([ADR 0014](docs/adr/0014-public-translate-page.md)) |
| 📝 Planned | Ansible Vault for secrets ([plan](docs/plans/ansible-vault.md)); complete user removal ([plan](docs/plans/user-removal.md)); services built from their repo's latest GitHub release (first: the translator API); failure drills and speed measurements ([plan](docs/plans/failure-drills.md)); an API for the Sternensturm leaderboard |
| ⏸ On hold | Admin actions on processes and services from the live view ([ADR 0020](docs/adr/0020-live-view-process-actions.md); only a simulation in the local preview) |
