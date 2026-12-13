# ADR 0006: Three access levels: public, VPN, SSH

- **Status:** Accepted (all three levels in use: SSH since 2026-11-19, public website 2026-11-23, VPN lab site 2026-12-02)
- **Date:** 2026-11-21

## Context

More people will use the lab: friends and family, guests, and later anyone
who reads the portfolio. They need different amounts of access, and so far
the rules for this are spread over several ADRs:

| Rule | Where |
|---|---|
| Nothing is open to the internet | [ADR 0001](0001-tailscale-for-remote-access.md) |
| SSH with keys only | [ADR 0002](0002-ssh-key-only-authentication.md) |
| Linux accounts and roles (admin / member / guest) | [ADR 0003](0003-central-user-management-ansible.md) |
| Others join by invitation to the tailnet | [ADR 0004](0004-access-for-others-via-tailnet-invite.md) |
| Host firewall: SSH only through Tailscale | [ADR 0005](0005-host-firewall-nftables.md) |

This ADR puts them together into **one model with three levels**, so it's
clear for every person what they can reach and how they get there.

A domain name will be bought in the next few days. Until then there's no public
level.

## Decision

Access is built in **three levels**. Each level adds something to the one
before it, and each has its own gate:

| Level | Who | What they can reach | The gate |
|---|---|---|---|
| **1. Public** (outside the VPN) | Anyone on the internet | Portfolio pages, a public status page (later) | **Not available yet**, waits for the domain. Never a port on the home network (see below) |
| **2. VPN** | People invited to the tailnet | The lab's web services through the Pi (HTTPS `:443`): status page, translation previews; full videos after logging in to the web app | Tailscale invite ([ADR 0004](0004-access-for-others-via-tailnet-invite.md)) |
| **3. SSH** | VPN users who also get a Linux account | A shell on the Pi and the Jetson, with the rights of their role | Linux account + SSH key, managed with Ansible ([ADR 0002](0002-ssh-key-only-authentication.md), [ADR 0003](0003-central-user-management-ansible.md)) |

*Today (2026-12-13):* level 1 is the website `polcarboni.dev` through a Cloudflare
Tunnel ([ADR 0011](0011-public-website-cloudflare-tunnel.md)); level 2 is the lab
site `lab.polcarboni.dev` with the live view, graphs and users page
([ADR 0016](0016-vpn-only-lab-site.md)). 📝 *Proposed:* a login on the lab's web
app that unlocks more of the lab's APIs for a person, for example full videos
from the translator or more personal requests.

Inside level 3, the role decides what a person may do:

| Role | Who | Can do |
|---|---|---|
| `guest` | Recruiters, short visits | Look around, read-only showcase; no tunnels, limited CPU/memory, account expires |
| `member` | Friends and family | Own workspace, shared folder, GPU, rootless containers; no sudo |
| `admin` | The owner only | Everything (sudo, Docker, Ansible) |

Rules that hold for every level:

- **A higher level always needs the lower one** (except public): no SSH without
  the VPN, no web services without the VPN.
- **The Pi is the only door for web traffic.** Other people never connect
  to a service on the Jetson or the laptop directly.
- **Nothing in the house is open to the internet.** When the public level
  comes, it's served **from outside the home network** (for example a static
  site host), or through an outbound-only tunnel, decided in its own ADR.
  No router port forwarding.
- **Most people only need level 2.** An SSH account is given only when
  someone needs a shell, not by default.

## How each level is enforced today

| Level | Network: can the packet arrive? | Login: who is let in? |
|---|---|---|
| 1. Public | Nothing listens publicly | n/a |
| 2. VPN | Tailscale lets only tailnet devices in; host firewall: only listed ports on `tailscale0` (today: `22`; `443` on the Pi when the web services arrive) | Web app login for full videos (later) |
| 3. SSH | Port 22 on `tailscale0` only, **for every tailnet user** | Only users in `ssh-users` with a known key (`AllowGroups ssh-users`, key-only) |

So today a VPN-only user **can reach** port 22, but has no account and is
refused (`Permission denied (publickey)`). *Since 2026-12-02 the Pi also accepts
`443` on `tailscale0` (lab site).*

## Alternatives considered

| Option | Why not |
|---|---|
| Two levels only (VPN = SSH for everyone) | Most people only need a web page. A shell account for each of them is more to manage and more to protect |
| Web login as the third level (instead of SSH) | Login is a feature of one web app, not a network level. It stays, inside level 2 |
| Public level now, through a port on the router | Breaks ADR 0001. Wait for the domain, and serve it from outside the home |
| Tailscale Funnel for the public level | Publishes a port of a home machine to the internet. Possible later, but only with its own ADR |

## Consequences

**Positive**

- One table answers "what can this person reach?". It's in the README and in the
  guides for the owner and for new users.
- Taking away a level is one action: remove from the tailnet (levels 2–3), or
  remove the Linux account (level 3 only).
- Existing setup doesn't change: ADRs 0001–0005 stay as they are.

**Negative / accepted for now**

- **Level 3 is enforced only by Linux.** Every tailnet user can reach port 22.
  Kept this way on purpose for ease of use
  ([ADR 0007](0007-tailscale-access-policy.md)); OK while only trusted people
  and short-term visitors are invited.
- **Level 2 has nothing to offer yet.** The web services on the Pi (DNS, reverse
  proxy, HTTPS) are the next steps of the
  [gateway plan](../plans/pi-gateway-and-translation-service.md).
  *Solved on 2026-12-02: the lab site (ADR 0016).*

**Follow-ups**

- ✅ **Domain:** once bought, use it for the internal service names too (for example
  `status.lab.<domain>`, resolved only inside the VPN). Then Let's Encrypt
  (DNS-01) can issue certificates that every browser trusts, with no port opened
  and nothing to install on users' Windows or Linux computers. So decide the
  DNS names (gateway plan Step 3) **after** the domain is bought.
  *Done: `polcarboni.dev` (2026-11-23); `lab.polcarboni.dev` resolves only
  inside the VPN, with a Let's Encrypt DNS-01 certificate (ADR 0016).*
- ✅ Tailscale access policy (ACL): see [ADR 0007](0007-tailscale-access-policy.md).
  Changed from the first idea (VPN users → `:443` only): for ease of use, **every
  tailnet user reaches `:22`** and Linux alone decides who gets a shell. Limiting
  `:22` to SSH users is left as a possible improvement (considered, not planned:
  see ADR 0007).
- ✅ Separate ADR for the public level: [ADR 0011](0011-public-website-cloudflare-tunnel.md).
