# Runbook: Tailscale access policy

Goal: replace the allow-all tailnet policy with one that allows only listed
ports ([ADR 0007](../adr/0007-tailscale-access-policy.md)):

| Who | Can reach |
|---|---|
| Owner (`group:admins`, only your logins) | Everything |
| Every tailnet user | Pi `:443` (web: the lab site) and `:22` on the Pi and the Jetson. (Pi `:8090`, the live view's own port, was removed with [ADR 0019](../adr/0019-lab-users-page.md) phase 1: see the [lab users runbook](lab-users.md).) |
| The Pi (`tag:gateway`) | Jetson `:8000` (translator API) and `:9100`, plus `:9101` on the tagged machines (monitoring) |
| Lab site roles | `admin` / `view` for `lab.polcarboni.dev`, as app grants in the same file ([lab users runbook](lab-users.md)) |
| Everything else | Blocked, and hidden from other users' device lists |

Policy file (redacted): [`tailscale/policy.hujson`](../../tailscale/policy.hujson).
Everything is done in the **Tailscale admin console** (a normal website, not
reached through the tailnet). A wrong policy can't lock you out of the console.

Status: applied 2026-11-21, fully verified 2026-11-22 (owner and a visitor).
Changed 2026-11-22: admins no longer reach members' devices, so members don't
see the owner's devices (ADR 0007, "Applied").

---

## 1. Before you start

| Check | How |
|---|---|
| SSH sessions open to the Pi and the Jetson | `ssh raspberrypi` and `ssh nvidia-jetson-orin-nx` in two terminals; keep them open until section 5 is done |
| You're an admin of the tailnet | Admin console → **Users**: your login has the role *Owner* or *Admin* |
| Your login name **as your devices use it** | On the laptop: `tailscale status`, owner column of your own line (e.g. `you@` = `you@github` if you sign in with GitHub). It can differ from the account that created the tailnet: list both in `group:admins`, use the devices' login in the owner test. Invited people are **never** listed |
| A non-admin tester (optional) | Someone already in the tailnet, for the tests in sections 4 and 5. If there's nobody, skip those parts |

---

## 2. Backup (rollback)

1. Admin console → **Access controls** → **JSON editor**.
2. Select all the text and save it in a private file on the laptop:

```bash
mkdir -p ~/home-lab/tailscale
nano ~/home-lab/tailscale/policy-before-2026-11-21.private.hujson
```

Paste, save (`Ctrl+O`, `Enter`, `Ctrl+X`). The file contains real logins:
`*.private.hujson` is gitignored, check with:

```bash
cd ~/home-lab && git status --short tailscale/
```

**Expected:** the private file is **not** listed (only `policy.hujson`, if it's new).

**Rollback at any point:** paste the backup back into the JSON editor → **Save**.

---

## 3. Phase A: tags (allow-all stays)

Nothing is blocked in this phase.

1. In the JSON editor, add this block next to what's already there
   (keep the existing allow-all rule):

```jsonc
"groups": {
	"group:admins": ["<your devices' login>", "<tailnet owner account>"],
},
"tagOwners": {
	"tag:gateway": ["group:admins"],
	"tag:gpu":     ["group:admins"],
},
```

2. **Save.** **Expected:** "Policy saved" with no error.
3. Admin console → **Machines** → `raspberrypi` → **⋯** → **Edit ACL tags** →
   add `tag:gateway` → **Save**.
4. Same for `nvidia-jetson-orin-nx` with `tag:gpu`.

**Expected:** in **Machines**, both show their tag, the owner shows as
*Tagged devices*. Key expiry stayed **on** when tagging (2026-11-21); it was
turned **off** for the Pi and the Jetson on 2026-12-12 (**Machines** → **⋯** →
**Disable key expiry**; [ADR 0007](../adr/0007-tailscale-access-policy.md)).

Check from a **new** terminal on the laptop:

```bash
tailscale status
ssh raspberrypi hostname
ssh nvidia-jetson-orin-nx hostname
```

**Expected:** both machines listed (owner `tagged-devices`), both `ssh` print
the host name.

Don't remove the tags later with `tailscale up --force-reauth` from an SSH
session over Tailscale: it drops the connection. The tags are harmless with
the allow-all rule, so phase A doesn't need a rollback.

---

## 4. Phase B: the rules

1. In the JSON editor, replace the whole policy with the content of
   [`tailscale/policy.hujson`](../../tailscale/policy.hujson), then:
   - `owner@github` → the login your devices use (2 places: `group:admins` and `tests`);
   - `owner@example.com` → the account that owns the tailnet, if different.
2. Save your real version privately too:
   `~/home-lab/tailscale/policy.private.hujson`.
3. **Save** in the editor.

**Expected:** "Policy saved". If a test fails, the editor shows which line and
**doesn't save**: nothing has changed, fix it and save again.

The default policy has an `"ssh"` block for *Tailscale SSH*. It's not in the
new policy on purpose: the lab uses OpenSSH, not Tailscale SSH.

---

## 5. Verify

From a **new** terminal (keep the old sessions open).

### Owner (laptop)

| Test | Command | Expected |
|---|---|---|
| ✅ SSH to the Pi | `ssh raspberrypi hostname` | `raspberrypi` |
| ✅ SSH to the Jetson | `ssh nvidia-jetson-orin-nx hostname` | The Jetson's host name |
| ✅ Own devices visible | `tailscale status` | Your devices, the Pi and the Jetson. **Other members' devices are not listed** (on purpose, since 2026-11-22: see ADR 0007) |
| ❌ Members blocked | Policy tests (run on every save) | Owner → member `:22` denied. Tailscale rejects the save if not |

### Non-admin tester (their device), if you have one

On Windows, easiest: they double-click
[`scripts/windows/lab-check.cmd`](../../scripts/windows/lab-check.cmd) and send
you the report ([how to read it](../../scripts/windows/README.md)). Expected:
"Other people's devices: none visible", SSH port reachable, SSH login refused
without an account. Or by hand:

| Test | Command | Expected |
|---|---|---|
| ✅ Pi reachable | `tailscale ping raspberrypi` | `pong from raspberrypi …` |
| ✅ Port 22 reachable, no account | `ssh <name>@raspberrypi` | `Permission denied (publickey)` (or a login, if they have an account) |
| ❌ Your laptop hidden | `tailscale status` | Your laptop and phone are **not** listed; the Pi and the Jetson are |
| ❌ Your laptop blocked | `tailscale ping <your laptop name>` | Fails / no reply |

If anything is wrong: rollback (section 2), then look at it calmly.

When all tests pass: close the old SSH sessions, set ADR 0007 to **Accepted**,
and update the status line at the top of this runbook.

---

## 6. Later changes

| Change | What to edit |
|---|---|
| A new service on the Pi on another port | Add the port to the Pi grant, add a test, save |
| The Pi needs a Jetson port (monitoring, API) | New grant `{"src": ["tag:gateway"], "dst": ["tag:gpu"], "ip": ["tcp:<port>"]}` + test |
| A new lab machine | Tag it in **Machines**; add `tagOwners` + grants if it's a new tag |
| Invite or remove a person | Nothing: `autogroup:member` follows the tailnet's user list |
| Limit SSH to people with an account (ADR 0007: considered, not planned, 2026-12-13) | Add `"groups": {"group:ssh-users": [...]}` (their logins) and use it as `src` in the `:22` grant; from then on, giving SSH means Tailscale **and** Linux |

After every change: update `tailscale/policy.hujson` (redacted) in the repo
and the private copy.
