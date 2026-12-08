# Plan: remove a person completely (access, data, VPN)

Status: plan, not started (2026-12-08). Needs an ADR before any change.

## Goal

One clear procedure to remove a person from the lab: their access, **all**
their data, and their VPN connection, with a check at the end that nothing is
left. Today's procedure ([user management §7](../runbooks/user-management.md#7-remove-a-user))
only stops the login.

## What a person leaves behind

| # | Where | What | Removed today? |
|---|---|---|---|
| 1 | Pi + Jetson | Linux account (`passwd`, `group`, `shadow`) | ✅ `state: absent` |
| 2 | Pi + Jetson | Guest limits (`/etc/systemd/system/user-UID.slice.d`) | ✅ only while the entry stays in `users.yml` |
| 3 | Pi + Jetson | SSH key (`~/.ssh/authorized_keys`) | ⚠️ login stops, the file stays in the kept home |
| 4 | Pi + Jetson | Home `/home/NAME` (with rootless containers, images) | ❌ kept, deleted by hand later |
| 5 | Pi + Jetson | Files elsewhere: `/srv/lab/shared`, `/srv/ml/models`, `/tmp`, `/var/tmp` | ❌ not handled |
| 6 | Pi + Jetson | Running processes, open sessions | ❌ `userdel` **fails** while a process runs |
| 7 | Pi + Jetson | Cron jobs, mail spool, `/etc/subuid` + `/etc/subgid`, linger | ❌ not checked |
| 8 | Laptop | `keys/NAME.pub`, the entry in `users.yml` | ❌ by hand; deleting the entry frees the UID for reuse |
| 9 | Pi | Users page snapshot, pending requests about them | ⚠️ only after `users-snapshot.yml` |
| 10 | Tailscale | Their user and devices, `group:admins` in the policy | ❌ separate, admin console ([access levels §5](../runbooks/access-levels.md#5-remove-access)) |
| 11 | Pi + Jetson | Logs with their name (journal, auth log) | ❌ only when logs rotate out |

**UID reuse risk:** Linux stores the number, not the name. If an entry is
deleted from `users.yml`, `lab-requests.py --add` gives its UID to the next
person, who then owns any files the old person left behind.

## Decisions to take (ADR)

| # | Question | Recommendation |
|---|---|---|
| 1 | Their data: delete at once, or keep first? | Root-only archive for 30 days, then delete (a member can still get their work back) |
| 2 | Their files in shared folders: delete, or hand over? | Hand over to the admin (others may use them) |
| 3 | Their UID: reserve forever, or reuse? | Reserve: keep the entry as `state: absent` forever |
| 4 | VPN: automatic or manual? | Manual in the Tailscale console, but a numbered step of the same procedure, with a check |

## Steps

1. **Read-only check on `labtest`** (the real test guest; end date 2026-12-09):
   what it actually left behind, on both machines.

   ```bash
   lab 'id labtest
   sudo du -sh /home/labtest
   sudo find / -xdev -user labtest -not -path "/home/labtest/*" 2>/dev/null
   pgrep -u labtest -l; loginctl list-sessions --no-legend | grep labtest
   sudo crontab -l -u labtest
   grep labtest /etc/subuid /etc/subgid
   ls /var/lib/systemd/linger/
   ls -d /etc/systemd/system/user-$(id -u labtest).slice.d'
   tailscale status | grep -i labtest
   ```
2. **Decisions** above → ADR (Proposed).
3. **Ansible:** end sessions (`loginctl terminate-user`), archive or delete the
   home, hand over or delete files elsewhere, cron / subuid / linger, account
   removal; dry run shows all of it.
4. **Laptop side:** probably a `--remove NAME` mode in `scripts/lab-requests.py`
   (sets `state: absent`, keeps the entry, deletes `keys/NAME.pub`).
5. **Runbook:** one procedure covering rows 1–11, with positive and negative
   tests (login refused, `getent passwd` empty, `find -uid` empty, device gone
   from `tailscale status`). Replaces user management §7 and links access levels §5.
6. **Test on `labtest`**, then a portfolio write-up with the real output; ADR → Accepted.

## Related, done before this plan

- `scripts/lab-requests.py --add` (2026-12-08): add a person from the
  terminal (name, role incl. admin, pasted key or `.pub`, days). Runbooks not
  updated yet (user management §6, access levels §3, lab users §10).
