# ADR 0017: Live view agent runs as a fixed system user

- **Status:** Accepted (2026-12-02: applied on the Pi and the Jetson, users list checked)
- **Date:** 2026-12-02

## Context

The live view agent ([ADR 0009](0009-live-view.md)) runs on every lab server,
started by systemd for each viewer connection, in a sandbox. Until now it ran
as a **temporary user** (`DynamicUser=yes`): a user that exists only while
the agent runs.

Message format v2 adds a "users" list (who is logged in, and what their
processes use). The login sessions come from `loginctl`, which asks systemd's
login manager over D-Bus. Inside the sandbox this fails ("Transport endpoint
is not connected"). Tested on the Pi: **`DynamicUser=yes` alone** causes it;
the other restrictions don't matter. How it was found:
[portfolio write-up 04](../portfolio/04-live-view-users-sandbox.md).

## Decision

**The agent runs as a fixed system user, `lab-live`, on every server in
`[live_view]`.** All other sandbox settings stay.

| Part | Before | After |
|---|---|---|
| User | Temporary (`DynamicUser=yes`) | Fixed `lab-live`: system user, no password, no login shell, no home folder; created by Ansible (`live-view.yml`) |
| Groups | `jtop` on the Jetson (`SupplementaryGroups`) | Same |
| Read-only system, no `/home`, no devices, local sockets only, 128 MB, max 1 h | ✅ | ✅ unchanged |
| `loginctl` (who is logged in) | ❌ refused | ✅ |

## Alternatives considered

| Option | Why not |
|---|---|
| Keep `DynamicUser`, read systemd's session files (`/run/systemd/sessions/*`) | systemd marks these files as private, "do not parse": the format can change with any update |
| Keep `DynamicUser`, processes only (no login sessions) | Loses who is logged in, over SSH or not, and from which device: the main point of the feature |
| Find sessions from `sshd` helper processes | Works only for SSH, without the device; fragile (process names change between OpenSSH versions) |
| Run the agent as root | Far more rights than it needs |

## Consequences

- A permanent user `lab-live` exists on each server. It can't log in and owns
  no files.
- Slightly weaker isolation than a temporary user: files left by one agent run
  could be read by the next one. The agent writes no files (read-only system),
  so in practice nothing changes.
- The agent's own processes now show under `lab-live` (type "system") in the
  users list instead of a temporary service user.
- Rollback: `DynamicUser=yes` back in the template; the `users` field is then
  missing again, the rest keeps working.
