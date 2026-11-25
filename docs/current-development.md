# Current development

What is temporary or under review right now, and how to undo it.
Remove an entry once it's settled.

_Last updated: 2026-11-23_

## Open for now (accepted risks)

| Since | What | Why it's OK for now | Revisit when |
|---|---|---|---|
| 2026-11-23 | **No Ansible Vault**: secrets the playbooks need (first: the Cloudflare Tunnel token, ADR 0011) live in gitignored files on the laptop, unencrypted | Only on the owner's laptop, never committed (gitignore + gitleaks); one secret so far | Before adding a second secret, or before anyone else runs the playbooks: move them to Ansible Vault (encrypted, can be committed) |
| 2026-11-21 | **Port 22 open to every tailnet user** (ADR 0007): Linux alone decides who gets a shell | Ease of use: SSH is given or removed in one place. Only trusted people and short-term visitors, removed after their test | Before inviting anyone not trusted who stays: limit `:22` to a `group:ssh-users`. |
| 2026-11-19 | A test guest account (role `guest`) is active on both nodes | Used to try guest access; it expires on 2026-11-26 | After 2026-11-26: remove it ([runbook section 7](runbooks/user-management.md#7-remove-a-user)) |

Decision records: [ADR 0004](adr/0004-access-for-others-via-tailnet-invite.md), [ADR 0007](adr/0007-tailscale-access-policy.md).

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
