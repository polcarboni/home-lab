# ADR 0007: Tailscale access policy: ports by level, SSH open to the tailnet

- **Status:** Accepted (applied 2026-11-21)
- **Date:** 2026-11-21

## Context

Since [ADR 0004](0004-access-for-others-via-tailnet-invite.md) the tailnet
uses the default policy: **every tailnet user can reach every device and
every port**, including the owner's personal devices (laptop, phone). The host
firewalls ([ADR 0005](0005-host-firewall-nftables.md)) already limit the lab
nodes to SSH on `tailscale0`, but they don't protect devices outside the lab,
and any new service would be open to everyone.

[ADR 0006](0006-access-levels.md) defines three levels: public / VPN / SSH.
Its follow-up asks for a Tailscale policy before the first service goes live.

Who uses the VPN: the owner, **trusted people**, and **temporary visitors**
who are removed from the tailnet after they have tried the lab.

## Decision

Replace the allow-all policy with a policy that allows only listed ports.
Anything not listed is blocked.

| Who | Can reach | Why |
|---|---|---|
| `group:admins` (the owner only) | Every device, every port | Administration |
| Every tailnet user (`autogroup:member`) | Pi (`tag:gateway`) `:443` | Level 2: web services through the Pi |
| Every tailnet user (`autogroup:member`) | Pi and Jetson (`tag:gateway`, `tag:gpu`) `:22` | Level 3 login is decided by Linux, see below |

- **Machines get tags** (`tag:gateway` = Pi, `tag:gpu` = Jetson). Rules point
  at tags, not at machine names or IPs. Only admins may set tags.
- **SSH is not split at the Tailscale level.** Every tailnet user can reach
  port 22, and **Linux alone decides who gets a shell**: key-only login
  ([ADR 0002](0002-ssh-key-only-authentication.md)) and
  `AllowGroups ssh-users` ([ADR 0003](0003-central-user-management-ansible.md)).
  A VPN user without an account gets `Permission denied (publickey)`.
- **Invited people are not listed in the policy.** `autogroup:member`
  (everyone in the tailnet) is kept by Tailscale, so inviting or removing
  someone never changes the policy. Only the owner's login is in it
  (`group:admins`). `autogroup:admin` was tried and doesn't include the
  tailnet Owner role.
- **Tests in the policy** check the owner's rules on every save; Tailscale
  refuses a policy whose tests fail. What members can reach is tested with a
  real device (a test needs a real login, and member logins aren't listed).
- The policy is kept in the repo, redacted, in
  [`tailscale/policy.hujson`](../../tailscale/policy.hujson). The live copy is
  in the Tailscale admin console.

**Chosen for ease of use:** giving or removing SSH is one change in one place
(`users.yml` + Ansible), with nothing to keep in sync in Tailscale.

## Alternatives considered

| Option | Why not (for now) |
|---|---|
| Keep the allow-all policy | Personal devices visible and reachable by every guest; every new service open to everyone |
| **Separate `group:ssh-users` in Tailscale** (only SSH users reach `:22`) | Safer (two gates for SSH instead of one), but every SSH change must be made in Tailscale **and** in Linux. **Possible improvement, see Consequences** |
| Tailscale SSH (Tailscale handles SSH logins) | Moves logins out of Linux and Ansible; the current key-only setup works |
| Rules per machine name or IP | Breaks when a machine is renamed or re-added; tags don't |

## Consequences

**Positive**

- Invited people reach only Pi `:443` and SSH on the lab nodes. Other ports,
  the laptop and personal devices are blocked, and are **hidden** from their
  device list.
- New services are closed to others by default: opening one is a deliberate
  policy change.
- Level 3 is managed in one place only (Linux, with Ansible).
- Rules point at roles (tags), so replacing a machine means tagging the new one.

**Things to know**

- **Tagged machines can't start connections to other tailnet devices** unless a
  rule allows it. No rule has `tag:gateway` or `tag:gpu` as source, so the Pi
  can't reach the Jetson (or the laptop) over Tailscale. Replies to connections
  that others started still work. Add a rule when the Pi needs the Jetson.
- Tagging didn't turn off login key expiry (keys expire in May 2027).
  Check in **Machines**; turn it off there (**Disable key expiry**) before then,
  or re-authenticate the machine.

**Negative / accepted for ease of use**

- **Port 22 is reachable by every tailnet user,** not only by people with an
  account. SSH has one gate (the login) instead of two (network + login). A
  bug in the SSH server that works before login would be reachable by every
  invited person.
- Accepted because only trusted people and short-term visitors are invited,
  and visitors are **removed from the tailnet after their test**
  ([access levels runbook](../runbooks/access-levels.md), section 5).

**Follow-ups**

- **Possible improvement:** add `group:ssh-users` to the policy and limit
  `:22` to it. One group and one line; then giving SSH needs both Tailscale and
  Linux. Do it **before inviting anyone who isn't fully trusted, or who stays
  long-term without needing a shell.**
- When the Pi needs to reach the Jetson (monitoring, translation API), add a
  `tag:gateway → tag:gpu:<port>` rule.

This ADR replaces the "default policy stays" part of ADR 0004.

## Applied (2026-11-21)

- Pi tagged `tag:gateway`, Jetson tagged `tag:gpu` (admin console).
- Policy saved; the owner test in the policy passed. A first try with
  `autogroup:admin` failed the owner test: the tailnet **Owner** role is not in
  `autogroup:admin`, so `group:admins` (owner's login only) is used.
- Owner checks: SSH to the Pi and the Jetson OK, all devices still listed.
- **Not tested yet:** a non-admin user's view (no other users in the tailnet
  at the time). Do it with the next visitor
  ([runbook](../runbooks/tailscale-access-policy.md), section 5).
