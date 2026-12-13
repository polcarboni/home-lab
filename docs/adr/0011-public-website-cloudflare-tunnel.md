# ADR 0011: Public website on the Pi through a Cloudflare Tunnel

- **Status:** Accepted (site live 2026-11-23, redirects 2026-11-25)
- **Date:** 2026-11-23

## Context

The public level of [ADR 0006](0006-access-levels.md) ("level 1") waits for a
domain. The owner has chosen (2026-11-23):

- Two domains: **`polcarboni.dev`** (the real site) and **`polcarboni.com`**,
  which only **redirects** to `.dev`.
- The site is **self-hosted on the Raspberry Pi**, not on an external host.
- It's reached through a **Cloudflare Tunnel**.

The rule stays: **nothing in the house is open to the internet**
([ADR 0001](0001-tailscale-for-remote-access.md)): no router port forwarding,
no new port on the Pi's network interfaces.

## Decision

```
Visitor ──HTTPS──▶ Cloudflare ◀──outgoing tunnel── Pi: cloudflared ──▶ 127.0.0.1:8080 web server
                     │                                                   (static files only)
polcarboni.com ──────┘ 301 redirect to https://polcarboni.dev (at Cloudflare, never reaches the Pi)
```

| Part | Choice |
|---|---|
| **Registrar + DNS** | Cloudflare, for both domains (DNS, tunnel and redirect in one place) |
| **Redirect** | `polcarboni.com` and `www.polcarboni.com` → `https://polcarboni.dev` (301), a Cloudflare redirect rule. `www.polcarboni.dev` → `polcarboni.dev` the same way |
| **Tunnel** | `cloudflared` on the Pi as a systemd service. It only makes an **outgoing** connection to Cloudflare; nothing listens for the internet |
| **What the tunnel exposes** | Only `polcarboni.dev` → `http://127.0.0.1:8080`. An explicit list: Grafana, the live view, SSH and everything else stay VPN-only |
| **Web server** | `nginx` (Debian package), listening on `127.0.0.1:8080` only, serving static files from the repo (`services/website/`). *Since 2026-12-01: built from the website's private repo ([ADR 0015](0015-website-from-private-repo.md))* |
| **HTTPS** | Certificate at Cloudflare's edge (automatic). Cloudflare → Pi runs inside the encrypted tunnel; the last hop is plain HTTP on the Pi's own loopback |
| **Tunnel secret** | The tunnel token lives only on the Pi (and in a gitignored file on the laptop). Never committed. No Ansible Vault yet: an accepted risk in [current development](../current-development.md), to be replaced by Vault later (📝 [plan](../plans/ansible-vault.md)) |
| **Automation** | Ansible playbook `website.yml`: nginx, site files, `cloudflared` and its service |

The Pi's host firewall ([ADR 0005](0005-host-firewall-nftables.md)) does **not**
change: the tunnel is outgoing traffic and the web server only listens on loopback.

## Consequences

- ✅ Public site with no open port: a port scan of the home's public address
  and of the Pi shows nothing new.
- ✅ Visitors' addresses are visible to the site (Cloudflare passes them in a
  header, `CF-Connecting-IP`), for a later "who is connected" view. They're
  never committed (redaction policy).
- ⚠️ **Cloudflare sees all public traffic in clear text** (it ends HTTPS).
  Acceptable for a public, static site; VPN-only services never go through it.
- ⚠️ The site depends on Cloudflare and on the Pi and home internet being up.
- ⚠️ The Pi now serves strangers: keep the site static at first, nginx as an
  unprivileged user, and dynamic parts only with their own review. *First
  dynamic part: the translate backend, reviewed in [ADR 0014](0014-public-translate-page.md).*

## Alternatives considered

| Option | Why not |
|---|---|
| Port forwarding on the router | Breaks ADR 0001 |
| Tailscale Funnel | No custom domain (only `….ts.net` names) |
| External static host (GitHub Pages, Cloudflare Pages) | Simpler, but the owner wants it self-hosted on the Pi |
| Rented server (VPS) as a reverse proxy | Monthly cost and one more machine to maintain, for the same result |

## Follow-ups

- ✅ Runbook: create the tunnel, apply, verify (positive: the site opens on mobile
  data; negative: no new listening port, Grafana not reachable via the domain), roll back:
  [website runbook](../runbooks/website.md).
- ✅ VPN-only names under the domain with Let's Encrypt (DNS-01):
  `lab.polcarboni.dev` ([ADR 0016](0016-vpn-only-lab-site.md)).
