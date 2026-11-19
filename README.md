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
  internet ([ADR 0001](docs/adr/0001-tailscale-for-remote-access.md)).
- **SSH:** key-only (Ed25519), no password or root login
  ([ADR 0002](docs/adr/0002-ssh-key-only-authentication.md)). Done on the
  Raspberry Pi and the Jetson. Tailscale ACLs to restrict who reaches which
  host are planned.
- **How-to:** [SSH access runbook](docs/runbooks/ssh-access.md): set up keys,
  disable passwords, add or revoke keys and users, recover from a lockout.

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
| [0003](docs/adr/0003-central-user-management-ansible.md) | Central user and group management with Ansible (proposed) |

## Portfolio
Write-ups with real command output: see [docs/portfolio](docs/portfolio/README.md).

## Status
Early setup. SSH hardened on all nodes (key-only); next: Tailscale ACLs. No services deployed yet.
