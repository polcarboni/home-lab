# ADR 0005: Host firewall with nftables, default drop

- **Status:** Accepted (applied on the Pi and the Jetson, 2026-11-20)
- **Date:** 2026-11-20

## Context

The network map of 2026-11-20 (`hosts/pi/README.md`, `hosts/jetson/README.md`)
showed:

- No firewall of our own on any node. The only rules are Tailscale's (and
  Docker's on the Jetson), with `policy accept`: every port is reachable from
  the tailnet, the home Wi-Fi and, if the router lets it through, the internet.
- Both nodes have **public IPv6 addresses** and `sshd` listens on all of them.
  Whether the router blocks inbound IPv6 could not be tested.
- The home Wi-Fi is shared with other people.
- The Pi uses nftables (Tailscale via `iptables-nft`); the Jetson uses
  `iptables-legacy` (Tailscale + Docker), but its kernel supports nftables.

The Tailscale ACLs (ADR 0004 follow-up) are postponed. A host firewall protects
every path (VPN, Wi-Fi, cable, internet), not only the VPN.

## Decision

- Each node gets **its own nftables table** (`inet lab`, IPv4 + IPv6), separate
  from Tailscale's and Docker's tables, which are left untouched. A packet must
  pass every table, so a drop in ours is final.
- **Inbound: default drop.** Allowed:

  | Traffic | From |
  |---|---|
  | Replies to connections the node started (`established,related`) | anywhere |
  | Loopback | the node itself |
  | ICMP / ICMPv6 (ping, IPv6 neighbour discovery) | anywhere |
  | Tailscale tunnel, UDP 41641 | anywhere |
  | DHCP / DHCPv6 replies, mDNS (`avahi`) | home LAN interfaces only |
  | **SSH (22)** | **`tailscale0` only**: any tailnet device; login is decided by Linux accounts and keys (ADR 0002, 0003) |

- **No SSH from the home Wi-Fi or cable**, not even as a fallback: anyone on the
  shared Wi-Fi could reach it, and a device can't be identified reliably by its
  LAN address. Fallback if Tailscale breaks: local console (Pi), USB network
  (Jetson).
- Outbound and forwarding are not restricted by this table.
- Rollout is lockout-safe: validate with `nft -c`, load with an automatic undo
  timer, test from a new session, then make it permanent with Ansible.

## Exception: the Jetson uses iptables-legacy (2026-11-20)

NVIDIA's kernel (`5.15-tegra`) ships only the nftables core
(`CONFIG_NF_TABLES=m`), without the add-ons the rules need: `nft_ct`
(connection state), `nft_counter`, `nft_limit`, `nft_log`. `nft -c` fails with
`Could not process rule: No such file or directory`. The iptables-legacy
equivalents (`xt_conntrack`, `xt_limit`, `xt_LOG`, `xt_addrtype`) are present,
and Tailscale and Docker already use iptables-legacy there.

- Same rules, written for iptables-legacy (`rules.v4` / `rules.v6`), loaded by a
  small script through the same `lab-firewall.service`.
- They live in the **`mangle` table** (chain `LAB-INPUT`, first rule of mangle
  `INPUT`), not in `filter`. In iptables the first ACCEPT in a table wins, and
  Tailscale's `ts-input` (accept everything from `tailscale0`) sits at the top
  of filter `INPUT` and is put back there when Tailscale restarts. The mangle
  table is checked before filter, so our drops come first regardless of
  Tailscale's order. An ACCEPT in mangle only passes the packet on to filter,
  where Tailscale's anti-spoofing rules still apply.
- Alternative rejected for now: building the missing nftables modules for the
  NVIDIA kernel (own kernel build, redone on every kernel update).

## Consequences

- Home Wi-Fi and internet (IPv6) can no longer reach SSH or any future service.
- New services need an explicit rule (e.g. 443 on the Pi for the gateway).
- Tailscale features that listen on the node (Taildrop, peer API) are blocked
  unless a rule is added.
- Name resolution must go through Tailscale: on the Pi, names currently resolve
  via the home router, so node-to-node traffic **by name** would use the Wi-Fi
  path and be dropped. Fix in the DNS step before relying on it.
  🟡 *Still open (2026-12-13): on the Pi, the Jetson's name resolves through
  the home router. Nothing relies on it: the playbooks look up Tailscale
  addresses (`tailscale ip`).*
- Docker on the Jetson: published container ports pass through `FORWARD`, not
  `input`; they need a separate review when containers are deployed.
  ✅ *The translator API uses host networking, so these rules apply
  ([ADR 0013](0013-translator-api.md)).*
