# Users and groups as code: Ansible across the Pi and the Jetson

**Goal:** stop managing access per host and per person. Every account, group,
SSH key and sudo rule is described in one place in this repo and applied to
both nodes with one command. SSH changes from "these users may log in" to
"members of this group may log in".

**Sides:** 💻 laptop (Ansible core 2.16.3, the control node) → 🍓 Raspberry Pi 5
(Debian 13) and 🟩 Jetson Orin NX, over Tailscale. Nothing is installed on the
nodes; Ansible only needs SSH and Python there.

**Related:** [ADR 0003](../adr/0003-central-user-management-ansible.md),
[runbook](../runbooks/user-management.md), the code in [`ansible/`](../../ansible/).

> **Redaction note:** public keys are truncated (`AAAAC3Nza…d1v2`) and the
> private user list is not shown. Everything else is real output.

## 0. Starting point

💻 Read-only snapshot of both nodes:

```console
$ ansible lab -m shell -a 'id; stat -c "%a %n" ~; ls -ld /srv/lab 2>&1; sudo -n true 2>/dev/null && echo "sudo: no password" || echo "sudo: asks password"; true'
raspberrypi | CHANGED | rc=0 >>
uid=1001(polcarboni) gid=1001(polcarboni) groups=1001(polcarboni),27(sudo),100(users)
700 /home/polcarboni
ls: cannot access '/srv/lab': No such file or directory
sudo: no password
nvidia-jetson-orin-nx | CHANGED | rc=0 >>
uid=1000(polcarboni) gid=1000(polcarboni) groups=1000(polcarboni),4(adm),24(cdrom),27(sudo),29(audio),30(dip),44(video),46(plugdev),104(render),...,994(docker),...
750 /home/polcarboni
ls: cannot access '/srv/lab': No such file or directory
sudo: asks password

$ ansible lab -b -K -m shell -a 'sshd -T | grep -Ei "^(allowusers|allowgroups)"'
raspberrypi | CHANGED | rc=0 >>
allowusers polcarboni
nvidia-jetson-orin-nx | CHANGED | rc=0 >>
allowusers polcarboni
```

(`CHANGED` is normal for `shell`: Ansible can't know what a raw command did.)

Two hosts that drifted apart: different UIDs for the same admin, different
home permissions, and SSH access tied to one user name.

## 1. The model: roles are bundles of groups

| Group | GID | Grants |
|---|---|---|
| `ssh-users` | 3000 | SSH login (`AllowGroups ssh-users`) |
| `lab-admins` | 3001 | sudo with own password, `docker` |
| `gpu` | 3002 | `video` + `render` |
| `lab-shared` | 3003 | read/write in `/srv/lab/shared` |
| `ssh-restricted` | 3004 | no forwarding, no tunnels |

| Role | Groups | Extras |
|---|---|---|
| `admin` | `ssh-users`, `lab-admins`, `gpu`, `lab-shared` | keeps existing groups |
| `member` | `ssh-users`, `gpu`, `lab-shared` | UID 5001–5099, rootless Podman |
| `guest` | `ssh-users`, `ssh-restricted` | UID 5101–5199, expiry date required, 50 % CPU / 2 GB RAM |

Adding a person means one entry in a (gitignored) list:

```yaml
lab_users:
  - name: polcarboni
    role: admin
```

## 2. The dry run, and what it caught

💻 `--check` rehearses everything and changes nothing; `--diff` shows the
before/after of every file.

```console
$ ansible-playbook site.yml --check --diff -K
TASK [User accounts] ***********************************************************
failed: [raspberrypi] (item=polcarboni (admin, present)) =>
    msg: Group lab-admins does not exist

PLAY RECAP *********************************************************************
nvidia-jetson-orin-nx      : ok=3    changed=1    unreachable=0    failed=1 ...
raspberrypi                : ok=4    changed=1    unreachable=0    failed=1 ...
```

**Finding 1: a dry run can't see its own changes.** The group task only
*pretends* to create `lab-admins`, so the next task can't add a user to it. The
first rehearsal stopped before the interesting parts. Fix: tasks that depend on
earlier changes continue during a dry run only
(`ignore_errors: "{{ ansible_check_mode }}"`).

With that fix, the rehearsal ran to the end:

```console
TASK [SSH keys (exclusive; only the keys in keys/<name>.pub)] ******************
--- before: /home/polcarboni/.ssh/authorized_keys
+++ after: /home/polcarboni/.ssh/authorized_keys
@@ -1,2 +1 @@
-ssh-rsa AAAAB3Nza…JWnQnw== NVIDIA-SDK-Manager
 ssh-ed25519 AAAAC3Nza…d1v2 polcarboni@hp-probook-450-g7 2026-11-18

changed: [nvidia-jetson-orin-nx] => (item=polcarboni)

TASK [sshd hardening drop-in (AllowGroups)] ************************************
@@ -1,5 +1,6 @@
-# Managed by home-lab, see docs/adr/0002-ssh-key-only-authentication.md
+# Managed by Ansible (home-lab/ansible), see docs/adr/0002 and docs/adr/0003.
+# Manual edits will be overwritten.
 PasswordAuthentication no
 KbdInteractiveAuthentication no
 PermitRootLogin no
-AllowUsers polcarboni
+AllowGroups ssh-users

PLAY RECAP *********************************************************************
nvidia-jetson-orin-nx      : ok=11   changed=8    unreachable=0    failed=0 ... ignored=1
raspberrypi                : ok=12   changed=6    unreachable=0    failed=0 ... ignored=1
```

**Finding 2: a forgotten login key.** The Jetson accepted a second key, a
4096-bit RSA key added by NVIDIA SDK Manager when the board was flashed. Its
private half lives on another PC. The playbook manages keys exclusively, so it
would have removed it; the dry run made that visible *before* it happened. The
key was unused, so I removed it by hand first (with a backup and a second
session open), and the next dry run showed `ok` for the keys on both nodes.

The sshd diff was exactly the intended one-line change.

## 3. Applying it

Safety first: one root session open per node (an sshd reload doesn't drop
existing sessions), then apply.

```console
$ ansible-playbook site.yml --diff -K
TASK [Capability groups] *******************************************************
changed: [raspberrypi] => (item=ssh-users)
...
TASK [User accounts] ***********************************************************
changed: [raspberrypi] => (item=polcarboni (admin, present))
changed: [nvidia-jetson-orin-nx] => (item=polcarboni (admin, present))
...
TASK [Lockout guard - every admin must be in ssh-users before sshd changes] ****
ok: [raspberrypi] => (item=polcarboni)
ok: [nvidia-jetson-orin-nx] => (item=polcarboni)

TASK [sshd hardening drop-in (AllowGroups)] ************************************
changed: [raspberrypi]
changed: [nvidia-jetson-orin-nx]

RUNNING HANDLER [Reload sshd] **************************************************
changed: [raspberrypi]
changed: [nvidia-jetson-orin-nx]

PLAY RECAP *********************************************************************
nvidia-jetson-orin-nx      : ok=12   changed=8    unreachable=0    failed=0 ... ignored=0
raspberrypi                : ok=13   changed=7    unreachable=0    failed=0 ... ignored=0
```

The lockout guard checks that the admin really is in `ssh-users` **before**
sshd is told to allow only that group.

💻 Running the same command again:

```console
PLAY RECAP *********************************************************************
nvidia-jetson-orin-nx      : ok=11   changed=0    unreachable=0    failed=0 ...
raspberrypi                : ok=12   changed=0    unreachable=0    failed=0 ...
```

`changed=0`: the playbook describes a state, not a sequence of commands, so it
is safe to run any time.

## 4. Proving it

💻 From a new terminal (new SSH connections use the new rules):

```console
$ ssh raspberrypi 'id'
uid=1001(polcarboni) gid=1001(polcarboni) groups=1001(polcarboni),27(sudo),44(video),100(users),992(render),3000(ssh-users),3001(lab-admins),3002(gpu),3003(lab-shared)

$ ssh -t raspberrypi 'sudo -k; sudo whoami'
[sudo] password for polcarboni:
root

$ ssh -o PubkeyAuthentication=no -o PreferredAuthentications=password raspberrypi
polcarboni@raspberrypi: Permission denied (publickey).
$ ssh root@nvidia-jetson-orin-nx
root@nvidia-jetson-orin-nx: Permission denied (publickey).
```

**Finding 3: a parent folder with the wrong permissions.** The "after" snapshot
showed:

```console
drwxrws--- 4 root lab-shared 4096 Nov 19 17:30 /srv/lab
```

Ansible created `/srv/lab` implicitly, with the settings of the first folder
inside it (`shared`, `2770`). That would have hidden `/srv/lab/showcase`, the
folder meant for guests, from everyone outside `lab-shared`. Fix: declare the
parents explicitly (`root`, `0755`) before their children. Dry run, apply:

```console
drwxr-xr-x 4 root root       4096 Nov 19 17:30 /srv/lab
drwxrws--- 2 root lab-shared 4096 Nov 19 17:30 /srv/lab/shared
drwxrwsr-x 2 root lab-admins 4096 Nov 19 17:30 /srv/lab/showcase
```

## 5. A test guest

A temporary account `labtest` (role `guest`, UID 5101, expiry date set) with
its own throw-away key, tested from the laptop with
`ssh -i ~/.ssh/labtest -o IdentitiesOnly=yes labtest@<node>`:

```console
$ $LT 'id'
uid=5101(labtest) gid=5101(labtest) groups=5101(labtest),3000(ssh-users),3004(ssh-restricted)
$ $LT 'ls /srv/lab/showcase && echo showcase ok'
showcase ok
$ $LT 'ls /srv/lab/shared'
ls: cannot open directory '/srv/lab/shared': Permission denied
$ ssh -i ~/.ssh/labtest -o IdentitiesOnly=yes -W localhost:22 labtest@raspberrypi
channel 0: open failed: administratively prohibited: open failed
stdio forwarding failed
$ ssh -t raspberrypi 'sudo chage -l labtest | grep "Account expires"'
Account expires                        : Nov 26, 2026
```

One more finding came out of this.

**Finding 4: limits that silently weren't applied.**

```console
TASK [Guest resource limits (systemd slice per UID)] ***************************
failed: [raspberrypi] (item=labtest) =>
    msg: Destination directory /etc/systemd/system/user-5101.slice.d does not exist

$ $LT 'systemctl show user-5101.slice -p CPUQuotaPerSecUSec -p MemoryMax'
CPUQuotaPerSecUSec=infinity
MemoryMax=infinity
```

`copy` doesn't create missing folders. Fix: create the drop-in folder first
(and remove it again when a guest is removed). After the fix:

```console
CPUQuotaPerSecUSec=500ms
MemoryMax=2147483648
```

**A side note on sudo.** Right after an Ansible run, the Pi reported
`sudo: no password`, although sudo now asks for one. `sudo -l` showed why:
Raspberry Pi OS sets `Defaults timestamp_type=global`, which shares the
remembered sudo password across all of a user's sessions for a few minutes.
`sudo -k` clears it; with that, the Pi asks for the password as expected.

## Result

| | Before | After |
|---|---|---|
| SSH access | `AllowUsers polcarboni` | `AllowGroups ssh-users` |
| Capability groups | none | 5, same GIDs on both nodes |
| Admin's lab groups | none | `ssh-users`, `lab-admins`, `gpu`, `lab-shared` |
| sudo on the Pi | no password | own password (`%lab-admins`) |
| Jetson home | `750` | `700` |
| Jetson `authorized_keys` | 2 keys (one unaccounted for) | 1 key |
| Shared folders | none | `/srv/lab/{shared,showcase}`, `/srv/ml/models` |
| Guests | not possible | restricted shell, no tunnels, 50 % CPU / 2 GB, expiry |
| Adding a person | edit every host by hand | one entry + one command |
| Second run | — | `changed=0` |

## What I learned

- **Rehearse, but know the rehearsal's limits.** A dry run is the cheapest place
  to catch a mistake (it caught a key I would have lost track of). It can't see
  its own changes, so dependent tasks must be allowed to continue there.
- **Exclusive management finds forgotten things.** Saying "these keys, and only
  these" turned up an old vendor key nobody would have looked for.
- **Read the "after" state, not just the green recap.** `failed=0` didn't show
  that `/srv/lab` got the wrong permissions; `ls -ld` did.
- **Test as the least privileged user.** The test guest found a problem
  invisible to an admin: resource limits that were never applied.
- **Edit sudoers on a copy.** `diff`, `visudo -cf`, then `cp` over the
  original, with a root session open. A broken sudoers file locks out sudo
  entirely.
