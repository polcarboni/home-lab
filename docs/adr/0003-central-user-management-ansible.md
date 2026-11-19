# ADR 0003: Central user and group management with Ansible

- **Status:** Proposed (being implemented)
- **Date:** 2026-11-18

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

_Proposed:_ manage users, groups, SSH keys, workspaces, the sshd hardening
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
  existing admin account is the exception: its UID differs (Pi 1001, Jetson 1000)
  and is left as is for now.
- Private homes (`0700`), a shared workspace for members, and a read-only
  showcase for guests.

_To be finalised once implemented._

## Alternatives considered

| Option | Why not (for now) |
|---|---|
| Manual per-node setup | The problem this ADR removes. |
| Central directory (Kanidm, lldap + SSSD, FreeIPA) | Changes take effect instantly, but it's one more service, and the node running it becomes critical for logins. Possible later upgrade. |
| Tailscale SSH | Can map each tailnet identity to a Linux account, but doesn't create accounts. It depends on Tailscale's control plane and doesn't cover LAN logins. |
| SSH certificates (own CA) | Replaces copying keys, but not account and group management. Could complement this later. |

## Consequences

_To be filled in._

**Follow-ups**

- Tailscale access policy that limits **ports, not devices**: guests (shared
  devices, `autogroup:shared`) reach port 22 only. Linux groups can't protect
  network services. **Do this before the first guest is added or the first
  service goes live.**
- Disk quotas, especially on the Jetson (model weights).
- Align the admin UID (Pi 1001 → 1000) before any shared storage between nodes.
- Unknown `user` login account on the Jetson: locked on 2026-11-18 (it had no
  SSH key and had never logged in). Remove it once it's confirmed unused.
