# Why `loginctl` failed inside a systemd sandbox

**Goal:** the live view agent ([ADR 0009](../adr/0009-live-view.md)) should
report who is logged in on each lab server (message format v2, "users").
Outside its sandbox it works; on the servers the list never arrived. Find the
cause by narrowing it down, without changing anything on the servers.

**Sides:** 💻 laptop (HP ProBook, Ubuntu) and 🍓 Pi (Debian 13), connected over
Tailscale. The agent runs on every lab server, started by systemd for each
viewer connection.

> **Redaction note:** Tailscale IPs are replaced with `100.64.0.x`. Everything
> else is real output.

## 0. Starting point

The agent asks `loginctl` (systemd's login manager, over D-Bus) for the login
sessions. On the Pi and the Jetson (noted on 2026-11-23), `loginctl` failed
inside the agent with *"Transport endpoint is not connected"*, so the agent left the `users` field out (by design: a failing collector only
drops its own fields). On the laptop, run by hand, the same code worked:

```console
$ timeout 7 python3 services/live-view/agent/agent.py | tail -1   # summarised
v = 2 | fields: v, host, time, cpu_pct, mem_pct, disk_pct, temp_c
   shell  | polcarboni | procs 115 | cpu 6.1 % | mem 5687.9 MB | sessions 1
   system | system     | procs 239 | cpu 1.1 % | mem 1626.9 MB | sessions 0
```

The difference: on the servers the agent runs inside a **systemd sandbox**
(`lab-live-agent@.service`):

| Setting | Effect |
|---|---|
| `DynamicUser=yes` | A temporary user that exists only while the agent runs |
| `ProtectSystem=strict` | The whole file system read-only |
| `ProtectHome=yes` | `/home` invisible |
| `PrivateDevices=yes` | Only basic devices (`/dev/null`, …) |
| `RestrictAddressFamilies=AF_UNIX` | Only local sockets, no network |
| `StandardInput/Output=socket` | Input and output are the viewer's TCP connection |

**Method:** rebuild the sandbox by hand with `systemd-run` (a temporary service
with the same settings, gone when it ends), confirm the error, then remove one
setting at a time. None of these tests change anything on the server.

## 1. Does `loginctl` work at all? (no sandbox)

🍓

```console
$ loginctl --no-pager list-sessions
SESSION  UID USER       SEAT  LEADER CLASS         TTY IDLE SINCE
      1  104 lightdm    -     1415   manager-early -   no   -
   7115 1000 polcarboni -     525674 user          -   no   -
   7116 1000 polcarboni -     525679 manager       -   no   -
     c1  104 lightdm    seat0 1409   greeter       -   no   -

4 sessions listed.
```

Yes. Session `7115` (class `user`) is my SSH login; the agent keeps only that
class (not the `manager` helper, not the desktop login screen `lightdm`).

## 2. The same command inside the sandbox (without the TCP connection)

Same five settings as the agent, but input/output on the terminal (`--pipe`).
First run by mistake on the laptop, which showed the same error:

💻

```console
$ sudo systemd-run --wait --pipe --quiet \
    -p DynamicUser=yes -p ProtectSystem=strict -p ProtectHome=yes \
    -p PrivateDevices=yes -p RestrictAddressFamilies=AF_UNIX \
    loginctl --no-pager list-sessions
Failed to list sessions: Transport endpoint is not connected
```

Finding: the error comes from the sandbox settings, **not** from the TCP
connection used as input and output.

## 3. Remove one setting at a time

One loop: first all five settings (the starting point), then each time all
but one.

🍓

```console
$ all="DynamicUser=yes ProtectSystem=strict ProtectHome=yes PrivateDevices=yes RestrictAddressFamilies=AF_UNIX"
$ printf '%-42s ' "with all settings:"
$ sudo systemd-run --wait --pipe --quiet $(for p in $all; do echo -p $p; done) loginctl --no-pager list-sessions 2>&1 | tail -1
$ for skip in $all; do
    props=""; for p in $all; do [ "$p" = "$skip" ] || props="$props -p $p"; done
    printf '%-42s ' "without $skip:"
    sudo systemd-run --wait --pipe --quiet $props loginctl --no-pager list-sessions 2>&1 | tail -1
  done
with all settings:                         Failed to list sessions: Transport endpoint is not connected
without DynamicUser=yes:                   4 sessions listed.
without ProtectSystem=strict:              Failed to list sessions: Transport endpoint is not connected
without ProtectHome=yes:                   Failed to list sessions: Transport endpoint is not connected
without PrivateDevices=yes:                Failed to list sessions: Transport endpoint is not connected
without RestrictAddressFamilies=AF_UNIX:   Failed to list sessions: Transport endpoint is not connected
```

**Finding: `DynamicUser=yes` alone causes it.** The system bus (D-Bus) drops
the connection of the temporary user; the other four restrictions don't matter.

## 4. Fixed user instead of a temporary one

To check before changing anything: the same sandbox, but with an existing
fixed user (`nobody`) instead of `DynamicUser`. Also the second call the agent
makes, `show-session` (details of one session: SSH or not, from where).

🍓

```console
$ sudo systemd-run --wait --pipe --quiet \
    -p User=nobody -p ProtectSystem=strict -p ProtectHome=yes \
    -p PrivateDevices=yes -p RestrictAddressFamilies=AF_UNIX \
    loginctl --no-pager list-sessions
SESSION  UID USER       SEAT  LEADER CLASS         TTY IDLE SINCE
      1  104 lightdm    -     1415   manager-early -   no   -
   7115 1000 polcarboni -     525674 user          -   no   -
   7116 1000 polcarboni -     525679 manager       -   no   -
     c1  104 lightdm    seat0 1409   greeter       -   no   -

4 sessions listed.
$ sudo systemd-run --wait --pipe --quiet \
    -p User=nobody -p ProtectSystem=strict -p ProtectHome=yes \
    -p PrivateDevices=yes -p RestrictAddressFamilies=AF_UNIX \
    loginctl --no-pager show-session $XDG_SESSION_ID -p Name -p Class -p Remote -p RemoteHost -p Leader
Name=polcarboni
Remote=yes
RemoteHost=100.64.0.1
Leader=525674
Class=user
```

**Finding: with a fixed user, both calls work** inside the same sandbox: the
list, and the details of my SSH session (remote, from the laptop's Tailscale
address). So the fix is to run the agent as a fixed system user
([ADR 0017](../adr/0017-live-view-agent-fixed-user.md)).

## 5. The fix, applied

The agent's service file: `DynamicUser=yes` replaced by a fixed system user
`lab-live` (created by Ansible), all other sandbox settings unchanged
([ADR 0017](../adr/0017-live-view-agent-fixed-user.md)). Dry run first, then
applied to both servers:

```console
$ ansible-playbook live-view.yml --tags agent --check --diff -K
…
TASK [Agent service (one agent per connection)] ****
-# Throw-away system user, created only while the agent runs.
-DynamicUser=yes
+# Fixed system user, created by live-view.yml (ADR 0017): no password, no
+# login, no home. Not DynamicUser: the system bus (D-Bus) refuses temporary
+# users, so loginctl (who is logged in) would fail.
+User=lab-live
+Group=lab-live
…
nvidia-jetson-orin-nx      : ok=11   changed=4    unreachable=0    failed=0    skipped=0    rescued=0    ignored=0
raspberrypi                : ok=10   changed=4    unreachable=0    failed=0    skipped=1    rescued=0    ignored=0
```

🍓 / Jetson: the new user (system user, no home, no login):

```console
polcarboni@raspberrypi:~ $ getent passwd lab-live
lab-live:x:996:981::/nonexistent:/usr/sbin/nologin
polcarboni@NVIDIA-Jetson-Orin-NX:~$ getent passwd lab-live
lab-live:x:999:993::/nonexistent:/usr/sbin/nologin
```

## Result

Before: the agent's lines had no `users` field. After: one connection to each
agent, the second line printed readably.

```console
polcarboni@raspberrypi:~ $ head -2 < /dev/tcp/127.0.0.1/9101 | tail -1 | python3 -c '…'
format v 2 | values: ['cpu_pct', 'mem_pct', 'disk_pct', 'temp_c']
  service 62260 | sessions 0 | from []
  service 62324 | sessions 0 | from []
  service 65053 | sessions 0 | from []
  ssh polcarboni | sessions 1 | from ['100.64.0.1']
  system system | sessions 0 | from []

polcarboni@NVIDIA-Jetson-Orin-NX:~$ head -2 < /dev/tcp/127.0.0.1/9101 | tail -1 | python3 -c '…'
format v 2 | values: ['cpu_pct', 'mem_pct', 'disk_pct', 'temp_c', 'gpu_pct', 'gpu_temp_c', 'power_w']
  service 62324 | sessions 0 | from []
  ssh polcarboni | sessions 1 | from ['100.64.0.1']
  system system | sessions 0 | from []
```

My SSH session shows on both servers (from the laptop's Tailscale address),
and the Jetson still has its GPU values: the `jtop` group works with the
fixed user too. The `service <number>` lines are programs running as
temporary users (`DynamicUser`), still shown by number.

A side lesson from checking: my first check command was
`timeout 4 cat < /dev/tcp/… | tail -1 | python3 …`, which printed only
"Terminated". `timeout` in front of a pipe stopped the whole chain; `head -2`
(stop after two lines) does the same job cleanly.

## What I took away

- **Narrow it down instead of guessing.** Rebuilding the sandbox with
  `systemd-run` and removing one setting per run found the cause in two
  commands, without touching the running service.
- **Separate the suspects first.** Test 2 ruled out the TCP connection
  (`StandardInput/Output=socket`) before looking at the restrictions.
- **`DynamicUser` has a cost:** a temporary user is stronger isolation, but
  some system services won't talk to it.
