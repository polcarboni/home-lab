# homelab

Personal home lab for self-hosting and a portfolio of sysadmin and data/AI/ML work.

## Nodes
| Node | Role |
|---|---|
| HP ProBook 450 G7 | Compute: VMs, containers, databases |
| Jetson Orin NX 16 GB | AI/ML: LLM inference, GPU containers |
| Raspberry Pi 5 | Always-on infra: DNS, reverse proxy, monitoring |

All nodes are connected over Tailscale; no ports are exposed to the internet
([ADR 0001](docs/adr/0001-tailscale-for-remote-access.md)).

## Layout
- `docs/`: architecture, ADRs, runbooks
- `hosts/`: per-node notes and setup
- `services/`: one folder per service (compose + README)
- `scripts/`: helper scripts

## Status
Early setup. Nothing deployed yet.
