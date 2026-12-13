# ADR 0020: Process and service actions from the live view (admins only)

- **Status:** ⏸ On hold (2026-12-14). Proposed; phase 0, the simulation, built 2026-12-05: preview only, not on the Pi
- **Date:** 2026-12-05

## Context

The live view ([ADR 0009](0009-live-view.md)) shows, per machine, who is
active and what their processes use. Today it only shows. The owner wants
admins to be able to act from the page: stop or kill a process, lower its
priority, restart a service. The same applies to the users page
([ADR 0019](0019-lab-users-page.md)), but **account changes are not part of
this ADR**: they stay requests (pending, then `users.yml` and Ansible by the
owner), as ADR 0019 decided. Groups change only through the role.

Process actions differ from account changes: they are **temporary** (a
process, a restart) and have no place in `users.yml`. So they can only act
directly on the machine.

Facts:

- The role (admin / view / none) comes from the Tailscale policy, checked by
  `web.py` with `tailscale whois` (ADR 0019, phase 2).
- The agent runs as `lab-live`, in a read-only sandbox (ADR 0017). It must stay
  read-only: everything it reads goes to every viewer.
- A PID can be reused: between "seen on the page" and "kill", the process may
  have ended and its number given to another one.

## Decision

**Admins can act on processes and services from the live view. Each action
runs directly, only on an allow-list, and is logged.** Built first as a
**simulation** (phase 0): the clicks change the fake data of the preview only.

```
browser (admin) ── POST /live-view/action {server, action, target} ──▶ web.py (Pi)
                                                           role = admin? allowed? log it
                                                                         │
                                                                         ▼
                                       phase 0: simulation inside web.py (preview, fake processes)
                                       later:   lab-actions on the machine (own small service)
```

| Part | Choice |
|---|---|
| **Who** | Role `admin` only, checked by `web.py` on **every** action (not only by hiding buttons). Members never see the buttons |
| **Actions** | Stop a process (SIGTERM), kill it (SIGKILL), lower its priority (renice 1 … 19, never higher), restart a service |
| **Targets** | Processes of **people** (members of `ssh-users`), and restart of a **fixed list of services** (in config, e.g. `translate-web`). Never `root`, "system", the agent (`lab-live`), `sshd`, `tailscaled`, `caddy` |
| **Same process** | The action names the PID **and its start time**; it is refused if they no longer match (PID reused) |
| **On the page** | A person's row opens their processes (name, PID, CPU, memory) with Stop / Kill / Lower priority; listed services get Restart. Every action asks to confirm ("Kill 1234 python3 of bob on raspberrypi?") |
| **Log** | Every action, allowed or refused: who (Tailscale login), when, machine, action, target, result. In `web.py`'s journal; later also on the machine |
| **Browser requests** | POST with a JSON body; `web.py` checks the `Origin` header (only the lab site), so another web page cannot send an action through an admin's browser |

### Later (real machines, not phase 0): who runs the action

A separate small service per machine, **`lab-actions`**, started per request
like the agent, reachable from the Pi only. Not root: its own system user with
only two Linux rights (`CAP_KILL`, `CAP_SYS_NICE`), and a polkit rule that lets
it restart **only** the listed services. It checks the allow-list again itself
(it does not trust `web.py` alone). The details get their own update of this
ADR before phase 2.

## Alternatives considered

| Option | Why not |
|---|---|
| Give the agent the rights | The agent's output goes to every viewer; a read-only agent is the reason it is safe to show to members |
| `web.py` runs `ssh` to the machines with a sudo rule | One more key with sudo rights on the Pi, the most exposed machine; sudo rules are easy to get too wide |
| Through Ansible, like account changes | A process action is over in seconds; a run of Ansible from the laptop is too slow and needs the owner |
| Any process and any service | One wrong click stops `sshd` or `tailscaled` and cuts off remote access |

## Consequences

**Positive**

- Admins can stop a runaway process without opening a terminal.
- The agent stays read-only; the rights to act sit in one small, separate place.
- Every action has a record: who, what, when.

**Negative / accepted**

- An admin's unlocked phone can stop people's processes (not accounts, not
  system services). Accepted for the lab; the log shows it.
- One more service per machine (later phases) to maintain and secure.

## Phases

| Phase | What | Real machines? | State |
|---|---|---|---|
| 0 | Simulation: buttons, confirm, `POST /live-view/action` in `web.py` (role, allow-list, log); `web.py --simulate-actions` makes up processes per person and applies the actions to them | No (preview only) | Built 2026-12-05 (`web.py --simulate-actions`; the Pi runs without it) |
| 1 | Per-process list from the agent (on request, for admins), still read-only | Yes (read) | ⏸ On hold |
| 2 | `lab-actions` service, polkit rule, firewall: from the Pi only; this ADR updated first | Yes | ⏸ On hold |
