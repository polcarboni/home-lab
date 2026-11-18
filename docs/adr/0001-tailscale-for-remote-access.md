
# ADR 0001: Use Tailscale for remote access
 
- **Status:** Accepted
- **Date:** 2026-11-18 (decision made 2026-11, recorded retroactively)
## Context
 
The lab has three nodes (laptop, Jetson Orin NX, Raspberry Pi 5) on a home LAN
(`192.168.0.0/24`), all on Wi-Fi. I need secure access to them, and to future lab
services, from outside the home.
 
Constraints:
 
- **The home router does not allow port forwarding.** No device on the LAN can
  accept inbound connections from the internet.
- Because of this, a plain WireGuard setup was tried and could not work: WireGuard
  needs at least one peer with a reachable endpoint (a forwarded UDP port).
- Maintenance should be low: no extra public server to run and patch if avoidable.
- Services should be private by default; public exposure must be a deliberate decision.
## Decision
 
Use **Tailscale** as the only remote-access path to the lab. MagicDNS is on, and
all nodes join a single tailnet. No ports are opened on the router.
 
## Alternatives considered
 
| Option | Why not (for now) |
|---|---|
| Plain WireGuard | Needs a forwarded port, which the router does not allow. |
| WireGuard via a cloud VPS hub | Works, but adds monthly cost, a public server to secure, and manual key/peer management. |
| Headscale (self-hosted Tailscale control server) | Removes the vendor dependency, but the control server must be reachable from the internet, so it also needs a VPS. Possible later upgrade. |
| Cloudflare Tunnel | Also outbound-only, but built for publishing web apps. Cloudflare terminates TLS, and it is awkward for SSH or a full private mesh. |
| ZeroTier | Similar mesh VPN and viable, but a smaller ecosystem and not WireGuard-based. |
 
## Consequences
 
**Positive**
 
- Works without port forwarding: nodes make only outbound connections, use NAT
  traversal to connect directly, and fall back to DERP relays when that fails.
- WireGuard encryption end to end; traffic goes directly between devices where possible.
- Identity-based access: each device is authenticated through SSO, and ACLs and
  tags can restrict who reaches what.
- Stable names via MagicDNS (e.g. `raspberrypi`), independent of LAN DHCP addresses.
- No VPN server of my own to maintain; the free personal plan covers the lab.
**Negative / accepted risks**
 
- Depends on Tailscale's hosted control plane for coordination and authentication.
  If it is unavailable, new connections and key renewals may fail.
- The Jetson's Tegra kernel lacks the iptables `connmark` match, so it can't be a
  subnet router or exit node. The Pi takes that role.
- No path to expose services publicly yet. If one is needed, it will be a separate
  ADR (e.g. Tailscale Funnel, Cloudflare Tunnel or a VPS).
**Follow-ups**
 
- Define Tailscale ACLs and tags (e.g. `tag:infra`, `tag:ai`, `tag:compute`).
- Evaluate Tailscale SSH to replace LAN-exposed OpenSSH on the Jetson and Pi.
- Consider the Pi as a subnet router and exit node.
- Revisit Headscale if vendor dependency becomes a concern.
 

