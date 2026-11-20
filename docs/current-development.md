# Current development

What is temporary or under review right now, and how to undo it.
Remove an entry once it's settled.

_Last updated: 2026-11-20_

## Open for now (accepted risks)

| Since | What | Why it's OK for now | Revisit when |
|---|---|---|---|
| 2026-11-19 | **No Tailscale ACLs:** the tailnet policy allows everything. Since 2026-11-20 the host firewalls (ADR 0005) limit tailnet users to SSH on the Pi and the Jetson | Only trusted people are invited; no services are running. ACLs postponed on 2026-11-20 | Before inviting anyone not fully trusted, or the first service goes live |
| 2026-11-19 | A test guest account (role `guest`) is active on both nodes | Used to try guest access; it expires on 2026-11-26 | After 2026-11-26: remove it ([runbook section 7](runbooks/user-management.md#7-remove-a-user)) |

Decision record: [ADR 0004](adr/0004-access-for-others-via-tailnet-invite.md).

## Under review

The access choice (invite into the tailnet, no device sharing, open policy for
now) touched these files:

| File | Change |
|---|---|
| `docs/adr/0004-access-for-others-via-tailnet-invite.md` | New ADR |
| `docs/adr/0003-central-user-management-ansible.md` | Follow-up points to ADR 0004 |
| `docs/runbooks/user-management.md` | "Network level" section: invite instead of sharing |
| `docs/runbooks/joining-the-lab.md` | Invite to the tailnet, short host names |
| `docs/current-development.md` | This file |
| `README.md` | ADR table, access section |

### How to undo it

The change is one commit (`docs: invite others into the tailnet (ADR 0004)`).
Find it with:

```bash
git log --oneline --grep='ADR 0004'
```

| Situation | Command | Effect |
|---|---|---|
| Not pushed yet | `git reset --hard <hash>~1` | Removes the commit completely (and anything after it) |
| Already pushed | `git revert <hash>` | Adds a new commit that undoes it; history stays |

Look at it first with `git show <hash>`.
