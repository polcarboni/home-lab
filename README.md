# homelab

Personal home lab for self-hosting and a portfolio of sysadmin and data/AI/ML work.

## Nodes
| Node | Role |
|---|---|
| HP ProBook 450 G7 | Compute: VMs, containers, databases |
| Jetson Orin NX 16 GB | AI/ML: LLM inference, GPU containers |
| Raspberry Pi 5 | Always-on infra: DNS, reverse proxy, monitoring |

## Access & security
- **Network:** all nodes are connected over Tailscale; no ports are exposed to the
  internet ([ADR 0001](docs/adr/0001-tailscale-for-remote-access.md)). Other people
  join by invitation to the tailnet; for now every tailnet user can reach every
  port ([ADR 0004](docs/adr/0004-access-for-others-via-tailnet-invite.md),
  tracked in [current development](docs/current-development.md)).
- **SSH:** key-only (Ed25519), no password or root login
  ([ADR 0002](docs/adr/0002-ssh-key-only-authentication.md)). Done on the
  Raspberry Pi and the Jetson. Tailscale ACLs to restrict who reaches which
  host are planned.
- **Host firewall:** nftables, default drop; SSH only through Tailscale, never
  from the home Wi-Fi or the internet
  ([ADR 0005](docs/adr/0005-host-firewall-nftables.md),
  [runbook](docs/runbooks/host-firewall.md)). Applied on the Pi; Jetson next.
- **Users & groups:** managed with Ansible from one list; SSH access by group
  (`AllowGroups ssh-users`), roles admin / member / guest
  ([ADR 0003](docs/adr/0003-central-user-management-ansible.md)).
- **How-to:** [SSH access runbook](docs/runbooks/ssh-access.md): set up keys,
  disable passwords, add or revoke keys and users, recover from a lockout.
  [User management runbook](docs/runbooks/user-management.md): add, test and
  remove users with Ansible.
  [Joining the lab](docs/runbooks/joining-the-lab.md): for new users, join the
  VPN and create an SSH key, in 2 steps.

## Layout
- `docs/`: architecture, ADRs (`adr/`), runbooks (`runbooks/`), portfolio write-ups (`portfolio/`)
- `hosts/`: per-node notes and setup
- `services/`: one folder per service (compose + README)
- `scripts/`: helper scripts

## Decisions
| ADR | Title |
|---|---|
| [0001](docs/adr/0001-tailscale-for-remote-access.md) | Use Tailscale for remote access |
| [0002](docs/adr/0002-ssh-key-only-authentication.md) | Key-only SSH authentication |
| [0003](docs/adr/0003-central-user-management-ansible.md) | Central user and group management with Ansible |
| [0004](docs/adr/0004-access-for-others-via-tailnet-invite.md) | Other people join by invitation to the tailnet |
| [0005](docs/adr/0005-host-firewall-nftables.md) | Host firewall with nftables, default drop |

## Portfolio
Write-ups with real command output: see [docs/portfolio](docs/portfolio/README.md).

## Status
Early setup. SSH hardened on all nodes (key-only); users and groups managed with
Ansible; host firewall on the Pi. Next: host firewall on the Jetson, then DNS.
No services deployed yet.
