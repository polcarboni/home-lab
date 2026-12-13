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
| `group:admins` (the owner's logins only) | Own devices and the lab computers (`autogroup:tagged`), every port. **Not** other members' devices (changed 2026-11-22, see below) | Administration |
| Every tailnet user (`autogroup:member`) | Pi (`tag:gateway`) `:443` | Level 2: web services through the Pi |
| Every tailnet user (`autogroup:member`) | Pi and Jetson (`tag:gateway`, `tag:gpu`) `:22` | Level 3 login is decided by Linux, see below |
| The Pi (`tag:gateway`) | Jetson `:8000` (translation API) and `:9100` (monitoring) | The Pi's web app uses the Jetson **for** VPN users, who never connect to the Jetson themselves (added 2026-11-21, ahead of the services) |

- **Machines get tags** (`tag:gateway` = Pi, `tag:gpu` = Jetson). Rules point
  at tags, not at machine names or IPs. Only admins may set tags.
- **SSH is not split at the Tailscale level.** Every tailnet user can reach
  port 22, and **Linux alone decides who gets a shell**: key-only login
  ([ADR 0002](0002-ssh-key-only-authentication.md)) and
  `AllowGroups ssh-users` ([ADR 0003](0003-central-user-management-ansible.md)).
  A VPN user without an account gets `Permission denied (publickey)`.
- **Invited people are not listed in the policy.** `autogroup:member`
  (everyone in the tailnet) is kept by Tailscale, so inviting or removing
  someone never changes the policy. Only the owner's logins are in it
  (`group:admins`): the login the owner's devices use, and the account that
  owns the tailnet.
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
  *Added the same day: Pi → Jetson `:8000` / `:9100` (see Applied), later `:9101`
  for the live view.*
- Tagging didn't turn off login key expiry (keys were due to expire in May 2027).
  **Turned off for the Pi and the Jetson on 2026-12-12** (section at the end). Personal
  devices (laptop, phone) keep expiry on: a lost device drops off by itself, and
  logging in again there is one click.

**Negative / accepted for ease of use**

- **Port 22 is reachable by every tailnet user,** not only by people with an
  account. SSH has one gate (the login) instead of two (network + login). A
  bug in the SSH server that works before login would be reachable by every
  invited person.
- Accepted because only trusted people and short-term visitors are invited,
  and visitors are **removed from the tailnet after their test**
  ([access levels runbook](../runbooks/access-levels.md), section 5).

**Follow-ups**

- **Considered, not planned (2026-12-13):** add `group:ssh-users` to the policy
  and limit `:22` to it. One group and one line; then giving SSH needs both Tailscale and
  Linux. Do it **before inviting anyone who isn't fully trusted, or who stays
  long-term without needing a shell.**
- ✅ Pi → Jetson `:8000` / `:9100` is open **before** the services exist, so they
  work when deployed. Same ports opened on the Jetson's host firewall
  (`tailscale0` only). If a service ends up on another port, change both.
  *Both in use: monitoring (`9100`) and the translator API (`8000`).*
- ✅ **Docker on the Jetson:** a port published by Docker (`-p 8000:8000`) skips
  the host firewall's INPUT chain and listens on every interface (also the home
  Wi-Fi). Publish it on the Tailscale address only, or use host networking, so
  the rules above still apply. *The translator API uses host networking
  ([ADR 0013](0013-translator-api.md)).*

This ADR replaces the "default policy stays" part of ADR 0004.

## Applied (2026-11-21)

- Pi tagged `tag:gateway`, Jetson tagged `tag:gpu` (admin console).
- Policy saved; the owner test in the policy passed.
- **Mistake found the same day:** `group:admins` held the account that
  *created* the tailnet (an email account, role Owner), but the owner's devices
  are signed in with a **different login** (GitHub, role Admin). So the policy
  treated the owner's laptop as a plain member. Signs: the laptop didn't see
  a member's PC (`tailscale ping <address>` → `no matching peer`), while the Pi
  did. SSH still worked only because every member may reach `:22`, so the
  "owner checks" had passed for the wrong reason.
  Fix: put the devices' login in `group:admins` and use it as the test `src`.
  After the fix the laptop lists the member's PC.
- This also explains the first try with `autogroup:admin`: the test used the
  Owner account, which isn't an Admin.
- **Lesson:** check *which login* the devices use (owner column of
  `tailscale status`) before writing rules for "me", and test the owner's
  access with something only an admin can do, not with SSH, which everyone
  may reach.
- **Pi → Jetson `:8000` / `:9100` added** (policy rule + Jetson host firewall).
  The policy test with a tag as `src` (`tag:gateway`) works. Tests: from the
  Pi, `8000` → `Connection refused` (reached, nothing listening yet) and `22`
  → timed out (Pi may not SSH to the Jetson); from the laptop via Tailscale
  refused, via the home Wi-Fi timed out. The Pi now lists the Jetson.
- **Visitor test, 2026-11-22** (a member's Windows 11 PC, `lab-check`):
  - **First run: owner's devices visible.** The member saw the owner's laptop,
    PC and phone (names only; no rule let them connect). Cause: the admin rule
    had `dst: ["*", "autogroup:member", …]`, and Tailscale shows a device
    **every peer that may reach it**, so allowing admin → member also showed
    the admin's devices to the member.
  - **Fix:** the admin rule's `dst` is now `["group:admins", "autogroup:tagged"]`:
    own devices and the lab computers only. Trade-off: the owner's devices can
    no longer reach members' devices (no remote help over the tailnet), and a
    member's PC no longer shows up in the owner's `tailscale status`.
    Policy tests added: owner → member denied; member → lab `:22` / `:443`
    allowed, member → owner and → Jetson `:8000` denied.
  - **Second run: 13 OK.** Only the Pi and the Jetson visible, `:22` reachable
    on both, SSH login refused without an account, `:443` not answering yet
    (expected). Relayed via DERP (works).
- **Lesson:** in Tailscale, *visibility follows access in both directions*.
  To hide devices from someone, they must not be reachable **from** your
  devices either, not just block them from reaching yours.

## Key expiry off for the lab machines (2026-12-12)

- Admin console → **Machines** → `...` → **Disable key expiry**, for
  `raspberrypi` and `nvidia-jetson-orin-nx`. Both rows now show
  **Expiry disabled**.
- Why: both are headless. An expired key drops them off the tailnet (no SSH,
  the Pi's pages can't reach the Jetson), and logging in again needs a local
  session (`sudo tailscale up` over the Jetson's USB cable) plus a browser.
  This matters most when the Jetson travels.
- Rollback: same menu → **Enable key expiry**.
