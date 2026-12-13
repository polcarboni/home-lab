# ADR 0003: Central user and group management with Ansible

- **Status:** Accepted (implemented on the Raspberry Pi 5 and Jetson Orin NX)
- **Date:** 2026-11-18 (proposed), 2026-11-19 (accepted)

## Context

After [ADR 0002](0002-ssh-key-only-authentication.md), every node accepts SSH
keys only, and `AllowUsers` lists the permitted accounts. Giving a new person
access means repeating the same work on every node: create the account, add
groups, install the key, and edit `AllowUsers`.

Requirements:

- Each person has their **own Linux account**. No shared accounts.
- Accounts, groups and UIDs/GIDs are **identical on every node**.
- What a user may do is decided **by Linux** (groups, sudo, file permissions).
  Tailscale should not restrict which devices a user can reach.
- One place to add or remove a user, applied to every node at once.

## Decision

Manage users, groups, SSH keys, workspaces, the sshd hardening
drop-in and sudo rules with **Ansible**, from the laptop. All of it is defined
in one file in this repo. sshd switches from `AllowUsers` to
`AllowGroups ssh-users`.

Access model (details in the [runbook](../runbooks/user-management.md#2-access-model-roles--capability-groups)):

- **Linux groups are capabilities**: `ssh-users`, `lab-admins` (sudo + docker),
  `gpu`, `lab-shared`, `ssh-restricted`.
- **Roles are bundles of groups**, defined only in Ansible:
  - `admin`: the owner only, the sole sudoer;
  - `member`: friends & family, who may use the GPU, the shared workspace and
    rootless containers, with no sudo and no docker;
  - `guest`: recruiters, with a restricted shell (no forwarding/tunnels), an
    account that expires and resource limits.
- Fixed UID/GID ranges keep IDs identical on all nodes: members 5001–5099,
  guests 5101–5199, groups 3000–3004. These avoid the `adduser` range
  (1000–1999) and NVIDIA's service accounts on the Jetson (2000–2009). The
  existing admin account keeps the UID it was created with; it differed
  (Pi 1001, Jetson 1000) and was aligned by hand to 1000 on 2026-11-20.
- Private homes (`0700`), a shared workspace for members, and a read-only
  showcase for guests.
- *Later:* CPU and memory limits per person for every role, changed through
  requests on the users page ([ADR 0019](0019-lab-users-page.md)).

Web-only access to future services (e.g. through the Pi as a gateway) doesn't
change this model: the groups and rights stay the same.

## Alternatives considered

| Option | Why not (for now) |
|---|---|
| Manual per-node setup | The problem this ADR removes. |
| Central directory (Kanidm, lldap + SSSD, FreeIPA) | Changes take effect instantly, but it's one more service, and the node running it becomes critical for logins. Possible later upgrade. |
| Tailscale SSH | Can map each tailnet identity to a Linux account, but doesn't create accounts. It depends on Tailscale's control plane and doesn't cover LAN logins. |
| SSH certificates (own CA) | Replaces copying keys, but not account and group management. Could complement this later. |

## Consequences

Applied on 2026-11-19; write-up with real output:
[portfolio 02](../portfolio/02-users-groups-ansible.md).

**Positive**

- One list and one command (`ansible-playbook site.yml`) define who can do what
  on every node. A second run shows `changed=0`.
- SSH access follows group membership (`AllowGroups ssh-users`), so adding or
  removing a person no longer touches the sshd config. This replaces the
  `AllowUsers` line from ADR 0002; the other ADR 0002 settings are unchanged.
- `authorized_keys` is managed exclusively: unknown keys are removed. The first
  dry run found and flagged an unused NVIDIA SDK Manager key on the Jetson.
- Guests are restricted (no forwarding/tunnels, CPU/memory limits, expiry date)
  and tested with a real guest account.

**Negative / trade-offs**

- sudo on the Pi now asks for a password (it didn't before).
- Changes take effect only when the playbook runs; there's no instant central
  directory.
- The user list and keys are private files on the laptop, outside git. Losing
  the laptop means rebuilding them (back them up).
- A removed user's home folder is kept and has to be deleted by hand.

**Follow-ups**

- ✅ Network access for others: invitation to the tailnet, open policy for now
  ([ADR 0004](0004-access-for-others-via-tailnet-invite.md)). Linux groups can't
  protect network services, so the port-limiting policy from ADR 0004 comes
  **before inviting anyone not fully trusted, or the first service**.
- 📝 Disk quotas, especially on the Jetson (model weights).
- ✅ Align the admin UID (Pi 1001 → 1000): done on 2026-11-20.
- ✅ Unknown `user` login account on the Jetson: locked on 2026-11-18, removed on
  2026-12-13 (left over from the first setup: never logged in, no processes, no
  files outside its home; home backed up on the Jetson).
