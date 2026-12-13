# ADR 0004: Other people join by invitation to the tailnet

- **Status:** Accepted. The temporary open policy ended on 2026-11-21
  ([ADR 0007](0007-tailscale-access-policy.md)).
- **Date:** 2026-11-19

## Context

Other people (friends, family, later guests) need to reach the lab. The lab
is only reachable over Tailscale ([ADR 0001](0001-tailscale-for-remote-access.md)),
and each person gets their own Linux account
([ADR 0003](0003-central-user-management-ansible.md)).

Tailscale offers three ways to let someone in:

| Option | How it works |
|---|---|
| **Invite into the tailnet** | The person becomes a user of this tailnet, with their own login |
| **Share devices** | Each device is shared separately into the person's *own* tailnet (`autogroup:shared`) |
| **Expose outside the VPN** | Tailscale Funnel (or similar) publishes a port to the internet |

## Decision

- **Invite people into the tailnet.** That's the only way in for others.
- **No device sharing** to other tailnets. It would have to be set up device by
  device for every person, outside the tailnet.
- **Nothing is exposed outside the VPN** (no Funnel, no public port), in line with
  ADR 0001.
- **For now, the default policy stays:** every tailnet user can reach every
  device and every port. Tightening it is a separate, later step.

This replaces the earlier plan in the user management runbook to add guests by
sharing devices.

## Consequences

**Positive**

- One place to manage access: the tailnet's user list, plus the Ansible user list
  for accounts.
- Short MagicDNS names (`raspberrypi`) work for everyone in the tailnet.
- Nothing is reachable from the internet.

**Negative / accepted risks (temporary)**

*Both solved on 2026-11-21 by ADR 0007: ports are limited per role, and invited
people see only the Pi and the Jetson.*

- **All ports are open to every tailnet user.** Linux still decides what happens
  after login (key-only SSH, `AllowGroups ssh-users`, groups, sudo), but any
  service listening on a node can be reached by every invited person.
- An invited person can see every device in the tailnet, including personal
  ones, not only the lab nodes.
- Accepted while only trusted people are invited and no services are running.
  Tracked in [current development](../current-development.md).

**Follow-ups**

- ✅ **Done in [ADR 0007](0007-tailscale-access-policy.md)** (applied 2026-11-21).
  Tailscale access policy (ACL) that limits **ports, not devices**: admin
  everything, others only what they need (SSH, later the Pi's `:443`). Steps
  are in the [gateway plan](../plans/pi-gateway-and-translation-service.md).
  **Do this before inviting anyone who isn't fully trusted, or before the first
  service goes live.**
- ✅ Check the Tailscale plan's user limit: 3 of 6 users on the free plan
  (2026-12-13); no upgrade planned.
