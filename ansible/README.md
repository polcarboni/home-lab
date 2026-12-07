# Ansible

Configuration as code for the lab. The laptop is the control node: every
playbook runs from this folder and reaches the Pi and the Jetson over Tailscale.

## How to run a playbook

```bash
cd ~/home-lab/ansible
ansible-playbook <playbook>.yml --check --diff -K   # 1. dry run: shows what would change
ansible-playbook <playbook>.yml --diff -K           # 2. apply
```

- `-K` asks for the sudo password (the same on both nodes).
- `--limit <host>`: only one node (`raspberrypi` or `nvidia-jetson-orin-nx`).
- `--tags <tag>`: only part of a playbook (tags listed below).
- Each playbook starts with a comment that explains it; the runbook has the full
  procedure, checks and rollback.

## Playbooks

| Playbook | What it does | Hosts | Options | Runbook |
|---|---|---|---|---|
| `site.yml` | Users, groups, SSH keys, workspaces, sshd and sudo policy | Pi + Jetson | none | [user-management](../docs/runbooks/user-management.md) |
| `firewall.yml` | Host firewall: default drop, SSH only through Tailscale | Pi (nftables), Jetson (iptables) | keep an SSH session open while applying | [host-firewall](../docs/runbooks/host-firewall.md) |
| `monitoring.yml` | node_exporter on every node; Prometheus and Grafana on the Pi | Pi + Jetson | none | [monitoring](../docs/runbooks/monitoring.md) |
| `updates.yml` | Turns on nightly automatic Debian / Ubuntu updates (never reboots) | Pi + Jetson | none | [updates](../docs/runbooks/updates.md) |
| `upgrade.yml` | Installs everything pending by hand, one host at a time; asks before installing | one host (`--limit`) | `-e reboot=true`, `-e include_nvidia=true` | [updates](../docs/runbooks/updates.md) |
| `live-view.yml` | Live view: agents on every node, web page on the Pi | Pi + Jetson | `--tags agent`, `--tags viewer` | [live-view](../docs/runbooks/live-view.md) |
| `website.yml` | Public website: nginx, Cloudflare Tunnel, `/tube/` and `/translate/` pages | Pi | `--tags tube`, `--tags translate`, `-e website_version=<commit>`, `-e translate_enabled=false` | [website](../docs/runbooks/website.md) |
| `lab-site.yml` | Lab site (VPN only): website look and Caddy HTTPS | Pi | `--tags look`, `--tags caddy`, `-e website_version=<commit>` | [lab-site](../docs/runbooks/lab-site.md) |

Which host belongs to which group (and so gets which playbook): `inventory.ini`.

## Common tasks

| I want to… | Command |
|---|---|
| Publish website changes (pushed to the website repo first) | `ansible-playbook website.yml --diff -K` |
| Give the lab site the new website look too | `ansible-playbook lab-site.yml --tags look --diff -K` |
| Add or remove a user | edit `group_vars/all/users.yml`, then `ansible-playbook site.yml --diff -K` |
| Deploy a live view code change | `ansible-playbook live-view.yml --diff -K` |
| Update one host by hand | `ansible-playbook upgrade.yml --limit raspberrypi -K` |

## Folder layout

| Path | What |
|---|---|
| `ansible.cfg` | Settings: inventory, remote user, output format |
| `inventory.ini` | Hosts, groups and per-host settings |
| `group_vars/` | Settings per group; `all/users.yml` is the real user list (**gitignored**; template: `users.example.yml`) |
| `templates/` | Config files filled in by Ansible (`.j2`) |
| `files/` | Files copied as they are: firewall rules, Grafana dashboards |
| `keys/` | Users' public SSH keys (**gitignored**) |
| `secrets/` | Tokens and API keys (**gitignored**, no Ansible Vault yet) |
