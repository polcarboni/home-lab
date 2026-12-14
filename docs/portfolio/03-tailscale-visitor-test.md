# Testing the access policy as a visitor: "hidden" wasn't hidden

**Goal:** prove that the Tailscale access policy from
[ADR 0007](../adr/0007-tailscale-access-policy.md) works for an invited person,
not just for the owner. Expected: they reach the lab (Pi and Jetson, SSH port,
web port later) and **can't see or reach the owner's personal devices**.

**Sides:** 🪟 a member's Windows 11 Pro PC (a real invited person, not an admin),
running [`lab-check.cmd`](../../scripts/windows/lab-check.cmd) →
🍓 Raspberry Pi 5 (`tag:gateway`) and 🟩 Jetson Orin NX (`tag:gpu`), over
Tailscale. The policy is edited in the Tailscale admin console.

**Related:** [ADR 0007](../adr/0007-tailscale-access-policy.md),
[runbook](../runbooks/tailscale-access-policy.md),
[`tailscale/policy.hujson`](../../tailscale/policy.hujson),
[lab check README](../../scripts/windows/README.md).

> **Redaction note:** Tailscale addresses → `100.64.0.x`, logins →
> `member@example.com` / `owner@`, the member's PC → `MEMBER-PC`, the owner's
> PC and phone → `owner-pc`, `owner-phone`. The public IP and the `netcheck`
> output are left out. Everything else is real output.

## 0. Why a visitor test

The owner's checks had already passed. But the owner is an admin, and an
admin's view says nothing about what a member sees. The only real test is
a member's own device. The person isn't technical, so the test had to run
with a double-click and produce a report they could send back.

## 1. Getting a script onto a stranger's Windows PC

Running the script was harder than writing it. Each obstacle and the fix:

| Obstacle | Fix |
|---|---|
| Raw link saved as `lab-check.cmd.txt`, even with *All files* selected (hidden extension: it *looked* right) | Link to the gist's **ZIP** instead: it downloads straight away, nothing to rename |
| SmartScreen: *"Windows protected your PC"* | **More info → Run anyway** |
| **Smart App Control** (Windows 11): blocked, no "Run anyway" button | Right-click → **Run as administrator** worked. Turning Smart App Control off is *not* an option: it can't be turned back on without reinstalling Windows |

## 2. First run: the owner's devices are visible

```text
LAB CHECK REPORT
Date:     2026-11-22 11:02:03
Computer: MEMBER-PC (Microsoft Windows 11 Pro)
Result:   12 OK, 1 to check, 0 failed

Status Check                                Info
------ -----                                ----
OK     Tailscale connected                  logged in as member@example.com
OK     Lab computer raspberrypi             visible and online
OK     Lab computer nvidia-jetson-orin-nx   visible and online
CHECK  Other people's devices               3 visible: owner-phone, owner-pc, hp-probook-450-g7
OK     Tailscale ping raspberrypi           relayed via DERP(fra) (works, a bit slower), 33ms
OK     Tailscale ping nvidia-jetson-orin-nx relayed via DERP(fra) (works, a bit slower), 30ms
OK     SSH port raspberrypi                 reachable
OK     SSH port nvidia-jetson-orin-nx       reachable
INFO   Web port raspberrypi (443)           not answering (timed out); expected until the lab's web pages are online
OK     SSH login raspberrypi                refused without an account (as expected)
OK     SSH login nvidia-jetson-orin-nx      refused without an account (as expected)

===== tailscale status =====
100.64.0.10  member-pc              member@          windows  -
100.64.0.11  owner-pc               owner@           windows  offline, last seen 7d ago
100.64.0.12  owner-phone            owner@           android  offline, last seen 3d ago
100.64.0.13  hp-probook-450-g7      owner@           linux    -
100.64.0.3   nvidia-jetson-orin-nx  tagged-devices   linux    -
100.64.0.2   raspberrypi            tagged-devices   linux    -
```

Everything worked except the one thing the ADR promised: the owner's laptop,
PC and phone were in the member's device list. No rule let the member
*connect* to them, so it was a privacy leak (device names, online status),
not an open door. But it was not what the ADR said.

## 3. The cause: visibility goes both ways

The admin rule allowed the owner to reach everything, members included:

```jsonc
{"src": ["group:admins"], "dst": ["*", "autogroup:member", "autogroup:tagged"], "ip": ["*"]},
```

Tailscale gives a device a peer list with everything it may reach **and
everything that may reach it**, because a connection needs both ends to know
about each other. "Admin may reach member" therefore also means "member sees
admin". To hide your devices from someone, their device must not be
reachable *from* yours either; blocking them from reaching you is not enough.

## 4. The fix

One rule changed. Admins now reach their own devices and the lab computers only:

```diff
-{"src": ["group:admins"], "dst": ["*", "autogroup:member", "autogroup:tagged"], "ip": ["*"]},
+{"src": ["group:admins"], "dst": ["group:admins", "autogroup:tagged"], "ip": ["*"]},
```

Plus policy tests, which Tailscale runs on every save (a failing test
blocks the save):

```jsonc
{"src": "owner@github",       "accept": ["tag:gateway:22", "tag:gpu:22", "tag:gateway:443", "tag:gpu:8000", "owner@github:22"],
                              "deny":   ["member@example.com:22"]},
{"src": "member@example.com", "accept": ["tag:gateway:22", "tag:gpu:22", "tag:gateway:443"],
                              "deny":   ["owner@github:22", "tag:gpu:8000"]},
```

**Trade-off:** the owner can no longer reach a member's PC over the tailnet
(e.g. for remote help), and members' PCs no longer show up in the owner's
`tailscale status`. Nothing in the lab needs that, so the privacy wins.

**Rollback:** the previous policy was saved first (private, gitignored copy);
pasting it back into the editor restores it.

## 5. Second run: 13 OK

The member ran the same script again:

```text
LAB CHECK REPORT
Date:     2026-11-22 20:46:42
Computer: MEMBER-PC (Microsoft Windows 11 Pro)
Result:   13 OK, 0 to check, 0 failed

Status Check                                Info
------ -----                                ----
OK     Tailscale connected                  logged in as member@example.com
OK     Lab computer raspberrypi             visible and online
OK     Lab computer nvidia-jetson-orin-nx   visible and online
OK     Other people's devices               none visible (as expected)
OK     Tailscale ping raspberrypi           relayed via DERP(fra) (works, a bit slower), 32ms
OK     Tailscale ping nvidia-jetson-orin-nx relayed via DERP(fra) (works, a bit slower), 49ms
OK     SSH port raspberrypi                 reachable
OK     SSH port nvidia-jetson-orin-nx       reachable
INFO   Web port raspberrypi (443)           not answering (timed out); expected until the lab's web pages are online
OK     SSH login raspberrypi                refused without an account (as expected)
OK     SSH login nvidia-jetson-orin-nx      refused without an account (as expected)

===== tailscale status =====
100.64.0.10  member-pc              member@          windows  -
100.64.0.3   nvidia-jetson-orin-nx  tagged-devices   linux    -
100.64.0.2   raspberrypi            tagged-devices   linux    -

===== ssh visitor-test@raspberrypi =====
visitor-test@raspberrypi: Permission denied (publickey).
```

## Result

| | First run | Second run |
|---|---|---|
| Owner's devices in the member's list | 3 (laptop, PC, phone) | **none** |
| Pi and Jetson visible, ping | ✅ | ✅ |
| SSH port 22 on both | reachable | reachable |
| SSH login without an account | refused | refused |
| Web port 443 | not open yet (expected) | not open yet (expected) |
| Policy tests | owner only | owner **and** member, incl. denies |

## What I learned

- **Test as the person the rule is for.** Every admin check passed; only a
  real member's device showed the leak.
- **In Tailscale, visibility follows access in both directions.** "Hidden"
  needs both "they can't reach me" *and* "I don't reach them".
- **Write the negative test into the policy.** The member → owner and
  owner → member denies now run on every save, so the leak can't come back
  silently.
- **The hardest part of a user-facing check is delivery.** File extensions,
  SmartScreen and Smart App Control took more round-trips than the script
  itself. A ZIP link plus a one-line "right-click → Run as administrator"
  instruction was what worked.

## Later

- 2026-12-02: port 443 opened for members with the lab site
  ([write-up 05](05-lab-site.md)).
