# ADR 0016: VPN-only lab site at lab.polcarboni.dev

- **Status:** Accepted (phase 1 applied 2026-12-02, phase 2 per-page access 2026-12-04)
- **Date:** 2026-12-02

> **Update 2026-12-14:** ✅ Phase 2 is done through [ADR 0019](0019-lab-users-page.md)
> (option B: lab roles in the Tailscale policy). `/` is a home page; the live view
> is at `/live-view/`, not `/live/` (`/liveview/` redirects). The "admin GUI"
> became the users page (ADR 0019) and the process actions
> ([ADR 0020](0020-live-view-process-actions.md), ⏸ on hold). Grafana behind the
> admin role: idea.

## Context

The live view page ([ADR 0009](0009-live-view.md)) is reached at
`http://raspberrypi:8090`. Two problems:

- **The short name is unreliable.** On the home network the router answers
  `raspberrypi` with the Pi's home address (search domain `home` comes before
  the tailnet one). The Pi's firewall accepts the page only on `tailscale0`, so
  the request times out. Only the full name (`raspberrypi.tailXXXXXX.ts.net`)
  or the Tailscale IP works everywhere.
- **No HTTPS, and a port in the URL.** The plan was always to move it behind
  HTTPS on `443` for VPN users ([ADR 0006](0006-access-levels.md),
  [ADR 0008](0008-monitoring-prometheus-grafana.md) phase 3).

The owner wants one named address for the lab's web pages. Later it will also
hold an **admin GUI** (manage accounts and settings without SSH, an overview of
the lab) that other VPN users must **not** reach.

## Decision

**One name, `lab.polcarboni.dev`, reachable only over the VPN.** For now it
shows the live view directly; more pages get their own path later. Built in
two phases.

```
browser (on the tailnet)
   │ https://lab.polcarboni.dev
   │ DNS (Cloudflare): lab.polcarboni.dev → the Pi's Tailscale IP (100.64.0.x)
   ▼
Pi :443 on tailscale0 ── Caddy (HTTPS, Let's Encrypt via DNS-01)
   └─ /  → 127.0.0.1:8090  (live view, web.py)
      later: /admin/, /grafana/ … (and the live view moves to /live/)
```

### Phase 1 (now): the name, HTTPS, live view

| Part | Choice |
|---|---|
| **Name** | `lab.polcarboni.dev`, one public DNS `A` record in Cloudflare pointing to the Pi's **Tailscale IP**. Anyone can look it up; outside the tailnet the address leads nowhere. Plus **split DNS** in the Tailscale console (`1.1.1.1` for this name only): some home routers drop answers pointing to `100.x` (added 2026-12-03, [runbook](../runbooks/lab-site.md) section 2.5) |
| **Certificate** | Let's Encrypt, **DNS-01** challenge through the Cloudflare API. No port opened to the internet. Needed anyway: `.dev` is HTTPS-only in every browser |
| **Web server** | **Caddy**, separate from the public site's nginx. Gets and renews the certificate itself |
| **Pages** | Only one: `/` → `127.0.0.1:8090` (the live view). No paths until there is a second page |
| **Who** | **Everyone on the tailnet** (admins and members, level 2) sees every page. Today there is only the live view, which members may already see |
| **Firewall (Pi)** | Open `443` on `tailscale0`; remove the `8090` rule; the live view socket listens on `127.0.0.1:8090` only |
| **Tailscale policy** | Members → `tag:gateway`: `tcp:443` only (drop `tcp:8090`) |
| **Look** | The website's `css/`, `js/`, `img/`, copied from its build (last pushed `main`) to the lab site at deploy time; lab pages add their own elements on top, using only the website's CSS variables. Nothing of the website is committed here |
| **Deploy** | New playbook `lab-site.yml` (look + Caddy); `website.yml` unchanged |

### Phase 2 (later, before the admin GUI): per-page access

When a second page arrives, every page gets its own path (the live view moves
to `/live/`; its page already uses relative links, so no code change) and `/`
becomes a short home page with links.

The Tailscale policy can only allow the whole of port `443`, not single pages.
So **Caddy decides per page**: for every request it asks Tailscale *who is this?*
(the Tailscale user behind the connection) and allows or refuses (`403`).

| Page | Admins | Members |
|---|---|---|
| `/live/` | ✅ | ✅ |
| `/admin/`, `/grafana/` (examples) | ✅ | ❌ 403 |

Where the "who sees what" list lives, to decide then:

- **A.** In the Caddy config (Ansible), with Tailscale user names in a gitignored file.
- **B.** In the Tailscale policy ("app grants"), read by Caddy; all access rules in one place.

The admin GUI itself (it could change accounts, so it is as powerful as root)
gets its **own ADR**; per-page access is a requirement for it, not the whole
protection.

## Risks

| Risk | Measure | Left over |
|---|---|---|
| The name and the Tailscale IP are public (DNS record, Certificate Transparency logs) | They lead nowhere outside the tailnet; Tailscale policy + Pi firewall still decide | Someone learns the lab has a `lab.` name |
| Cloudflare API token on the Pi (for DNS-01) | Token limited to **DNS edit on `polcarboni.dev` only**; file readable by Caddy only, never in the repo | Whoever gets root on the Pi can change DNS records of the domain |
| A VPN-only page leaks through the public tunnel | Separate program (Caddy) from the public nginx; Caddy listens only on the Tailscale IP | - |
| Phase 1: every VPN user sees every page | Only pages fit for members are added before phase 2 | Adding an admin page before phase 2 would expose it |
| Pages share one origin (cookies, browser storage) | Fine for small apps the owner controls | A big app with its own login can get its own name later |

## Alternatives considered

| Option | Why not |
|---|---|
| Keep `http://raspberrypi:8090` | Fails on the home network; no HTTPS |
| `tailscale serve` on the Pi | One command, real HTTPS, but only the `….ts.net` name, not the own domain |
| One name per service (`live.lab.polcarboni.dev`, …) | Needs a wildcard certificate and a home page of its own; paths give one entry point for everything |
| nginx for both public and VPN-only sites | Already on the Pi, but needs certbot, and one config mistake could serve a VPN-only page through the tunnel |
| Own DNS server on the Pi (name resolvable only inside the tailnet) | Hides the name, but one more service on the Pi; can be added later without changing the URL |

## Consequences

- One address for everything web in the lab: today `https://lab.polcarboni.dev`
  is the live view; later pages go under paths, and the live view's address
  changes to `/live/` (the old one can redirect).
- Caddy is a new service on the Pi to install and update (Ansible).
- `8090` is no longer reached directly; README Services table and the live view
  runbook change.

## Open points (decided 2026-12-02, [runbook](../runbooks/lab-site.md))

| Point | Decision | Not chosen |
|---|---|---|
| Caddy with the Cloudflare DNS plugin | Built on the laptop with `xcaddy` inside Caddy's official builder Docker image (`scripts/build-caddy.sh`), pinned versions; Ansible copies the binary | Prebuilt download (version not pinned); apt package + `add-package` (an `apt upgrade` drops the plugin) |
| Cloudflare token | Placed **by hand** on the Pi (`/etc/caddy/cloudflare.env`, root, `0600`), read by systemd; Ansible only checks it exists. Token limited to DNS edit on `polcarboni.dev` | Ansible Vault (not set up yet; possible later) |
| Website look | Copied from the website build by `lab-site.yml` (own build folder) | Loaded from `https://polcarboni.dev` at runtime (needs internet; scripts from the public site would run in future admin pages); built in the website repo (mixes public and VPN-only pages in one build) |
