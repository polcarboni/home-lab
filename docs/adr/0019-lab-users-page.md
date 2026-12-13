# ADR 0019: Lab users page: Linux accounts, access by Tailscale role

- **Status:** Accepted (all phases deployed and verified: 0–3 on 2026-12-04, 4–5 on 2026-12-05; first real change request applied 2026-12-07)
- **Date:** 2026-12-04

## Context

The Linux accounts on the lab machines are managed with Ansible from one file,
`users.yml` ([ADR 0003](0003-central-user-management-ansible.md)). To see who
has an account, what they may do, and whether every machine matches the list,
the owner has to log in over SSH. To change an account, the owner edits the
file on the laptop and runs the playbook.

Only guests have resource limits today (CPU 50 %, memory 2G, from
`group_vars/all/main.yml`). Members and the admin can use a whole machine.

The lab site `lab.polcarboni.dev` ([ADR 0016](0016-vpn-only-lab-site.md)) is
reachable only over the VPN and already shows the live view. ADR 0016 plans
per-page access (phase 2) before any admin page, and leaves open where the
"who sees what" list lives (A: a file in Ansible, B: the Tailscale policy).

The owner wants a page on the lab site that:

- shows the **Linux accounts** of each machine (not the Tailscale members);
- can be **viewed by every tailnet member**;
- can be **changed only by tailnet admins**, including each user's
  **CPU and memory limits per machine**.

## Decision

**One page, `/users/`, on the lab site.** It shows the Linux accounts of each
lab machine. **Tailscale decides who may open it and who may change
things. Linux and Ansible decide what the accounts are.**

```
browser ── https://lab.polcarboni.dev/users/
   ▼
Caddy (Pi :443) ── "who is 100.64.0.x?" ──▶ web.py /auth ── tailscale whois
   │                                         role from the policy: admin / view / none
   │  none → 403
   ▼
web.py /users/   view: accounts (fewer details)   admin: all details + "Confirm changes"
   ▲                                   │
   │ accounts.json (snapshot)          │ requests.json (pending)
   │ written by Ansible                ▼
laptop: helper ◀── fetches pending changes → writes users.yml → owner accepts the diff
        ansible-playbook site.yml --check --diff -K, then apply (by the owner)
```

The lab site gets a home page at `/` with links; the live view moves to
`/liveview/` (its old addresses keep answering). *Since 2026-12-14: `/live-view/`;
`/liveview/` redirects (`301`).*

### Who may do what: Tailscale

The Tailscale policy gives each person a **role for the lab site**, as an app
capability ("grant"). The Pi learns the role of each visitor from Tailscale
(`tailscale whois`: the connection's Tailscale address → device → login and
its capabilities), never from a list of its own.

| Who (policy) | Role | `/users/` |
|---|---|---|
| `group:admins` | `admin` | View all details + edit + "Confirm changes" |
| `autogroup:member` (everyone else on the tailnet) | `view` | View, fewer details |
| No role (e.g. role removed, whois fails) | — | `403` |

Policy sketch (redacted):

```jsonc
"grants": [
  { "src": ["group:admins"],     "dst": ["tag:gateway"],
    "app": { "polcarboni.dev/cap/lab": [{ "users": "admin" }] } },
  { "src": ["autogroup:member"], "dst": ["tag:gateway"],
    "app": { "polcarboni.dev/cap/lab": [{ "users": "view" }] } }
]
```

Checked in **two places**:

1. **Caddy** asks `web.py /auth` before forwarding any `/users/` request
   (`forward_auth`). `403` without a role.
2. **`web.py`** checks again on every data and change endpoint. The "confirm
   changes" endpoint accepts `admin` only.

**Default deny:** no answer from Tailscale means no role, which means `403`.

This settles ADR 0016's open question with **option B**: all network and page
access rules live in the Tailscale policy, which has tests.

### What the page shows: Linux accounts

| Field | `view` | `admin` |
|---|---|---|
| Machine, online / offline | ✅ | ✅ |
| Name, role, UID | ✅ | ✅ |
| Access (groups: ssh, sudo, gpu, shared, restricted) | ✅ | ✅ |
| Status (active, locked, expires in N days) | ✅ | ✅ |
| Matches `users.yml`? (✓ / ✗ / ?) | ✅ | ✅ |
| Limits (cores, memory) and use now ("1.8 G of 6 G") | ✅ | ✅ + edit |
| Active now (sessions, processes, CPU, memory) | ✅ | ✅ |
| Last login **time** | ✅ | ✅ |
| Last login **from** (address) | ❌ | ✅ |
| SSH keys (count, truncated fingerprints) | ❌ | ✅ |
| Home (mode, size), leftover homes, service accounts | ❌ | ✅ |

The hidden fields are **left out by `web.py`**, not just hidden in the browser.

### Where the data comes from

| Data | Source | Fresh |
|---|---|---|
| Accounts, groups, lock/expiry, keys, last login, homes, limits in force | **Ansible snapshot**: a read-only play runs on every machine as root (`getent`, `id`, `chage -l`, `passwd -S`, `lastlog`, `ssh-keygen -lf`, `stat`, `du`, `systemctl show user-<UID>.slice`), compares the results with `users.yml` on the laptop, and writes `/etc/lab-live/accounts.json` on the Pi (`root:lab-live`, `0640`) | When the play runs; the page shows "read …" |
| Active now, memory use now | The live view agents (existing, every 5 s) | Live |

Nothing new runs as root on the Pi or the Jetson, and the agents keep their
unprivileged user ([ADR 0017](0017-live-view-agent-fixed-user.md)).

### How changes happen: "Confirm changes" → `users.yml` → the owner runs Ansible

The page **never changes an account or a machine itself.** What an admin
changes on the page ends up as a change to **`users.yml`**, the file the
playbook reads. The playbook itself stays the same. The owner applies the
change on the laptop, as today.

| # | Where | Who | What |
|---|---|---|---|
| 1 | Page | Admin | **"Edit"** on a person's row (or **"+ Add person"**) opens a form: role, end date (guests), limits per machine (and name + SSH key for a new person). **"Send request"** sends **one request per person** with all of its changes, so it is withdrawn as a whole. (Changed 2026-12-05 from the first idea, editable rows + one "Confirm changes" button: too small to use, no way to add people) |
| 2 | Page → Pi | Admin | `web.py` checks the changes (allowed names, roles, dates, key format, limit bounds, size limit) and stores them as **pending** in `requests.json`. The rows show "⏳ pending" |
| 3 | Laptop | Owner | A helper command fetches the pending changes, writes them into `users.yml` (and `keys/`), and shows the diff. The owner accepts or refuses each change |
| 4 | Laptop | Owner | `ansible-playbook site.yml --check --diff -K`, then apply |
| 5 | Page | — | The next snapshot shows the new state: "⏳ pending" becomes ✓ |

Changes the page can request:

| Change | Fields |
|---|---|
| Add a person | name, role, (guest) end date, public key |
| Change role | name, new role |
| Extend / end a guest | name, new end date |
| Add / remove an SSH key | name, public key / fingerprint |
| Change limits | name, machine (or all), cores, memory, or "back to default" |
| Remove a person | name |

`users.yml` + Ansible stays the **only** source of truth (ADR 0003). The
laptop step works as the **second check for every change**: an unlocked
admin phone can only *ask* for a change, never make one.

### Resource limits per user

Every person gets **CPU and memory limits on each machine**: a default from
their role, which the owner can override per person and per machine.

**Mechanism** (already used for guests): a systemd drop-in per user,
`/etc/systemd/system/user-<UID>.slice.d/50-lab-limits.conf`. It caps
**everything** the user runs (SSH sessions, scripts, rootless containers),
**together**.

| Setting | Meaning | On the page |
|---|---|---|
| `CPUQuota` | CPU time; **100 % = one core** (Jetson: 8 cores = 800 %) | **Cores** (0.5, 1, 4 …) |
| `MemoryMax` | RAM, **including GPU memory on the Jetson** | GB |
| `MemorySwapMax` | Swap use. Always set (default `0`); without it a user at the limit spills into zram (7.6 GiB on the Jetson) and the limit is soft | Hidden, follows the default |
| `TasksMax` | Number of processes (stops fork bombs) | Hidden, role default |

**Which value applies:** per user **and** machine → per user → role default.

```yaml
# group_vars/all/main.yml: defaults per role (values to decide; examples)
lab_roles:
  member: { ..., limits: { cpu_quota: "400%", memory_max: "6G", memory_swap_max: "0" } }
  guest:  { ..., limits: { cpu_quota: "50%",  memory_max: "2G", memory_swap_max: "0" } }

# users.yml: optional overrides, written by the helper from the page
- name: anna
  role: member
  uid: 5001
  limits:
    nvidia-jetson-orin-nx: { memory_max: "10G" }
```

**Bounds** (checked by `web.py` and again by the playbook): cores from 0.5 to
the machine's core count; memory from 512M (2G for users with GPU access, see
below) to the machine's RAM minus a reserve for the system. A typo can't lock
a user out or starve the machine.

**What was tested on the Jetson (2026-12-04, as the admin user, temporary
limits that end with the test):**

| Test | Limit | Result |
|---|---|---|
| 4 busy processes | `CPUQuota=50%` | 12.7 + 12.7 + 11.8 + 10.8 = **48 %** in total; the machine stayed 92 % idle |
| RAM in 50 MB steps | `MemoryMax=300M`, swap 0 | Killed at 250 MB; kernel: `Memory cgroup out of memory … anon-rss:306220kB` |
| GPU in 256 MB steps (PyTorch, CUDA) | `MemoryMax=1500M`, swap 0 | Killed after **1024 MB on the GPU**; kernel: `anon-rss:1643944kB`. GPU memory **counts** toward the memory limit |
| Guest limits in force | from Ansible | `CPUQuotaPerSecUSec=500ms`, `MemoryMax=2147483648` |

Commands and full output: [lab users runbook, resource limits](../runbooks/lab-users.md#resource-limits-check-on-the-jetson).

Consequences of the tests:

- **One memory number caps RAM and GPU together** on the Jetson. There is no
  separate GPU memory limit, and none is needed.
- **The GPU can't be split** in compute share per user (the Orin has no way to
  do it). GPU access stays yes/no through the `gpu` capability.
- **PyTorch with CUDA needs about 0.5 GB before any model**, so users with GPU
  access need at least ~2 GB.
- Today's guest limit of 50 % is **half of one core** (≈6 % of the Jetson).

**One-time playbook change:** limits for every role (not only guests), the
per-user and per-machine overrides, `MemorySwapMax`, and the bounds check.
After that, only `users.yml` changes.

### Phases

| Phase | What | Real account data? | State |
|---|---|---|---|
| **0. Demo** | Home page, `/liveview/`, `/users/` with **fake** accounts (`dev/mock_users.json`) and a "Simulation" banner; the "active now" column is real | No | Deployed 2026-12-04 |
| 1 | The live view listens on `127.0.0.1:8090` only; the direct `:8090` firewall and policy rules are removed (otherwise Caddy can be bypassed) | No | Deployed 2026-12-04 |
| 2 | Grants in the Tailscale policy + `forward_auth` in Caddy + `/auth` in `web.py` (ADR 0016 phase 2) | No | Deployed 2026-12-04 |
| 3 | Snapshot play (`users-snapshot.yml`), then real account data on the page (view only) | Yes | Deployed 2026-12-04 |
| 4 | Change requests on the page (People card), the pending list and the laptop helper (`scripts/lab-requests.py`) | Yes | Deployed 2026-12-05; helper first used on real data 2026-12-07 |
| 5 | Limits for all roles in the playbook, then editing limits on the page | Yes | Deployed 2026-12-05 (Pi and Jetson) |

Phase 0 is safe to show to every VPN user because the accounts are fake.
Each phase is deployed from its own commit, and reverted by deploying the
previous one. Deploy, tests and revert: [lab users runbook](../runbooks/lab-users.md).

Implementation notes (phases 1–5):

- The role check runs `tailscale whois --json <visitor>` (no root needed) and
  caches the answer for 30 s, so a role removed in the policy stops working
  within 30 s.
- `accounts.json` is `root:lab-live 0640`; `web.py` (a `DynamicUser`) reads it
  through `SupplementaryGroups=lab-live`.
- "Locked" is the lab's way of locking (`usermod -L -e 1`, runbook); a
  password-less account with keys is not "locked".
- The snapshot shows the limits **in force** (from the user slices). Admins
  edit them through a change request (phase 4); `site.yml` checks them against
  the machine's bounds before writing the drop-in (phase 5).
- Only member → admin is allowed as a role move: every other move would
  need a new UID (or removing an end date) and is refused.

## Alternatives considered

| Option | Why not |
|---|---|
| Page applies changes directly (root helper on the Pi) | The page becomes as powerful as root; changes bypass `users.yml` and drift from it |
| Move `users.yml` and Ansible runs to the Pi (one-click changes) | The Pi gets root over the Jetson: a hacked Pi means a hacked lab. Possible later, with its own ADR |
| Role list in the Caddy config (ADR 0016 option A) | A second place for access rules, with real logins in a file on the Pi; no policy tests |
| Admin pages on a separate port (e.g. `:8443`), allowed only for admins in the policy | Strong and simple, but needs a port in the URL and two sites. Kept as a fallback |
| The agents read the accounts (no root) | They can't read lock/expiry (`/etc/shadow`), keys (`0700` homes) or home sizes |
| Show Tailscale members too | The tailnet is managed in the Tailscale console; the page is about the machines |
| Limits set live with `systemctl set-property` from the page | Fast, but changes the machine outside Ansible; lost or out of sync with `users.yml` |
| A separate GPU memory limit | Not available on the Jetson, and not needed: the memory limit already covers GPU memory (tested) |
| Central directory (Kanidm, lldap) | Already turned down in ADR 0003 |

## Consequences

**Positive**

- The owner sees every account on every machine, and whether it matches
  `users.yml`, without SSH.
- Drift (a missing account, a wrong group, an unknown account, a leftover
  home) is visible at a glance.
- Every person has fair CPU and memory limits, adjustable per machine; one
  user can't take the whole Jetson, GPU memory included.
- Access to the page follows the Tailscale policy: inviting or removing
  someone in Tailscale changes what they can see, with nothing to edit on the Pi.
- Changes still go through dry run → apply → verify, by the owner.

**Negative / trade-offs**

- Every tailnet member sees the account names, roles and limits of everyone
  on the machines.
- The page is only as fresh as the last snapshot.
- Changes aren't instant: they wait until the owner applies them on the laptop.
- One more dependency: if `tailscale whois` doesn't answer, the page refuses everyone.
- GPU compute can't be shared fairly; only memory is capped.
- `/` is now a home page: bookmarks of the live view at `/` land there.

## Risks

| Risk | Measure | Left over |
|---|---|---|
| Caddy bypassed via `:8090` | Phase 1: `127.0.0.1` only | — |
| Fake client address (`X-Forwarded-For`) | Caddy sets it itself (no `trusted_proxies`); `web.py` trusts it only from `127.0.0.1` | — |
| A member sees sensitive details | `web.py` leaves them out of the `view` data | Names, roles and limits are visible to the tailnet |
| A malicious or broken change | Strict input checks and bounds, size limit; nothing is applied automatically; the owner reviews each diff | A flood of requests (rate limit later) |
| A limit too low for real work (e.g. GPU user under 2 GB) | Lower bound 2G for GPU users; the page shows use vs limit | The owner must judge model sizes |
| Real account data in the public repo | `accounts.json` and `requests.json` live only on the Pi; the repo has fake data (`dev/mock_users.json`) | — |
| Demo data taken for real | Yellow "Simulation" banner on the page; fake names only | — |

## Follow-ups

- ~~**Fix soon (bug):** the summary counts an expired guest as "expiring soon"
  (any end date up to 7 days ahead, past dates included).~~ Fixed 2026-12-05:
  "expiring soon" counts 0–7 days ahead only; expired guests get their own
  red item ("1 guest expired"), shown only when there is one. Seen 2026-12-04
  with `labtest`.
*State on 2026-12-14:*

- ✅ ADR 0016: phase 2 decided here (option B).
- ✅ Grants for `admin` / `view` in the Tailscale policy. 📝 Policy tests for
  them: the policy tests check ports only; the roles are tested by hand
  ([runbook](../runbooks/lab-users.md)).
- ✅ ADR 0003: limits for all roles, and per-user / per-machine overrides (phase 5).
- ✅ Runbook: [lab users](../runbooks/lab-users.md) (snapshot play, helper, change
  workflow, role and limit tests).
- ✅ Portfolio write-ups: [02](../portfolio/02-users-groups-ansible.md),
  [07](../portfolio/07-account-change-requests.md).
- ✅ Cleanup: the locked account `user` on the Jetson was removed (2026-12-13).
- Accepted as is: the live view's own users table (ADR 0009) shows where SSH
  sessions come from (Tailscale addresses) to every visitor, while the users page
  shows them to admins only. Every visitor is a tailnet member.
- Ideas: a timer for the snapshot (the page refreshes without a playbook run);
  disk quotas (ADR 0003 follow-up); Grafana and other admin pages behind the same
  `admin` role.
