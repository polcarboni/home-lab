# Account changes from a web page, without giving the page root

_2026-12-07. Runbook: [lab users §10–11](../runbooks/lab-users.md#10-phase-4-change-requests).
Decision: [ADR 0019](../adr/0019-lab-users-page.md)._

## Problem

The lab's Linux accounts live in one file, `users.yml`, and Ansible applies
it to the Raspberry Pi and the Jetson ([ADR 0003](../adr/0003-central-user-management-ansible.md)).
The lab users page (`https://lab.polcarboni.dev/users/`, VPN only) already
showed the accounts. The next step: let an admin **ask** for a change from the
page (a new person, a role, an end date, CPU and memory limits) without:

- giving the web page the power to change accounts (it would be as strong as root);
- changing the machines behind `users.yml`'s back (the file must stay the one truth).

## Options

| Option | Why not / why |
|---|---|
| The page changes accounts directly (root helper on the Pi) | The most exposed machine gets a root path from the web; machines drift from `users.yml` |
| The page edits `users.yml` in the repo | Needs write access to the repo from the Pi; no review step |
| **The page stores a request; the owner applies it on the laptop** | Chosen: the page can only ask. Every change goes through `users.yml`, a diff, an Ansible dry run, and the owner |

## Design

```
admin's browser ──POST──▶ web.py (Pi)            checks role, Origin, names, dates, key, limit bounds
                           └─ requests.json        pending (0700, systemd StateDirectory)
owner's laptop: scripts/lab-requests.py ──ssh+sudo──▶ reads the pending list
                           ├─ checks again, asks y / n / s
                           ├─ edits users.yml (+ keys/NAME.pub), keeps users.yml.bak
                           └─ removes handled requests from the Pi
owner: ansible-playbook site.yml --check --diff, then apply
```

Two checks, on purpose: `web.py` refuses bad requests early, and the helper
checks everything again, because a date valid on Friday can be in the past
on Monday. The helper edits the file **line by line**, so comments and
layout stay, and compares the result with the same change made on the parsed
YAML before saving.

Limits became a per-person, per-machine setting in the same file:

```yaml
- name: anna
  role: member
  uid: 5001
  limits:
    nvidia-jetson-orin-nx: { cpu_quota: "400%", memory_max: "10G" }
```

`site.yml` turns it into a systemd drop-in for the user's slice
(`user-<UID>.slice.d/50-lab-limits.conf`), with `MemorySwapMax=0` so the
Jetson's zram swap can't soften the memory limit, and checks the values
against the machine's cores and RAM before writing anything.

## Result

The test account `labtest` had expired on 2026-11-26. A request from the page
asked for a new end date, 2026-12-06, but it was only reviewed on
2026-12-07. **Negative test**: the helper refuses it.

```
$ scripts/lab-requests.py
1/1. labtest (guest)   [id 983767c7, asked by owner@example, 2026-12-05 15:22:28]
     end date: 2026-11-26 → 2026-12-06
   !! cannot be applied: end date '2026-12-06' is not a date from today on
   Refuse it (n) or keep it pending (s)? [n/s] n

Removed 1 handled request(s) from the Pi's list.

Applied 0, refused 1, still pending 0.
```

A new request from the page, end date 2026-12-09. **Positive test**: applied,
and exactly one line of `users.yml` changes.

```
$ scripts/lab-requests.py
1/1. labtest (guest)   [id 89fccc84, asked by owner@example, 2026-12-07 11:37:47]
     end date: 2026-11-26 → 2026-12-09
   Apply to users.yml? [y/n/s] y

users.yml changed (old version: users.yml.bak):
@@ -4,4 +4,4 @@ lab_users:
     - name: labtest
       role: guest
       uid: 5101
-      expires_on: "2026-11-26"
+      expires_on: "2026-12-09"
Removed 1 handled request(s) from the Pi's list.

Applied 1, refused 0, still pending 0.
Next, nothing has changed on the machines yet:
  cd ~/home-lab/ansible && ansible-playbook site.yml --check --diff -K
```

Then `site.yml` on both machines. On the Pi and on the Jetson:

```
$ sudo chage -l labtest
Last password change                    : Nov 19, 2026
Password expires                    : never
Password inactive                    : never
Account expires                        : Dec 09, 2026
```

The account's end date moved; the password settings did not. After
`users-snapshot.yml`, the page shows `labtest` as an active guest again.

Limits, applied on 2026-12-05 with the role's default for guests:

```
$ systemctl show user-5101.slice -p CPUQuotaPerSecUSec -p MemoryMax -p MemorySwapMax
CPUQuotaPerSecUSec=500ms
MemoryMax=2147483648
MemorySwapMax=0
```

## What I learned

- **Let the web ask, not act.** The page holds only a list of requests; the
  rights to change accounts stay on the laptop, with a human in the loop.
- **Check at apply time, not only at send time.** The refused date was valid
  when it was sent. The second check caught it.
- **Edit config files like a person would.** Rewriting YAML from parsed data
  loses comments and order; a line edit plus a comparison with the parsed
  result keeps the diff to the one line that changed.
- **Some role moves aren't just a label.** Members and guests have their own
  UID ranges; moving between them would change file ownership, so the page
  allows only member → admin.
