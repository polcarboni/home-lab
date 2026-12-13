# Runbook: user and group management (Ansible)

Goal: every person has their **own Linux account**, with the **same groups,
UID/GID and SSH keys on every node**, all defined in one file in this repo and
applied with one command. What a user may do is controlled by Linux groups
(`sudo`, docker, GPU access), not by Tailscale.

Related: [ADR 0003](../adr/0003-central-user-management-ansible.md),
[SSH access runbook](ssh-access.md).

Status: applied on the Raspberry Pi and the Jetson (2026-11-19). Write-up with
real output: [portfolio 02](../portfolio/02-users-groups-ansible.md).

## 1. Prerequisites: Ansible on the control machine

Ansible runs on the laptop only. It connects to the nodes over SSH with the
existing key and needs only `python3` on the nodes (already present). Nothing
is installed on the Pi or the Jetson.

```bash
sudo apt install -y ansible
ansible --version | head -1
```

Check that it can reach every node. Use the **Tailscale names**, not `.local`
names, so this works from any network:

```bash
# first time per name: accept the host key interactively, because Ansible won't answer the prompt
ssh polcarboni@nvidia-jetson-orin-nx 'echo KEY-LOGIN-OK'

# read-only check: logs in and runs Python on each node, changes nothing
ansible all -i 'raspberrypi,nvidia-jetson-orin-nx,' -u polcarboni -m ping
```

Expected, for each node:

```
raspberrypi | SUCCESS => { ... "ping": "pong" }
nvidia-jetson-orin-nx | SUCCESS => { ... "ping": "pong" }
```

The trailing comma in `-i 'a,b,'` tells Ansible this is a list of hosts, not an
inventory file.

| Error | Cause | Fix |
|---|---|---|
| `UNREACHABLE … Could not resolve hostname` | `.local` (mDNS) name used outside the home Wi-Fi | Use the Tailscale name |
| `UNREACHABLE … Host key verification failed` | Name not yet in `known_hosts` | `ssh` to it once and accept the key |
| `UNREACHABLE … Permission denied (publickey)` | Key not offered | `ssh-add -l`; check the key is installed for that user |

## 2. Access model: roles → capability groups

Linux groups describe **what someone can do**. Roles describe **who someone
is**. A role is a bundle of groups, defined only in the Ansible variables;
Linux never sees it. Adding a user means choosing a role.

### Capability groups (Linux)

| Group | GID | Capability |
|---|---|---|
| `ssh-users` | 3000 | May log in via SSH (`AllowGroups ssh-users`) |
| `lab-admins` | 3001 | `sudo` (asks for the user's own password) and the system `docker` group, which is root-level |
| `gpu` | 3002 | The system `video` + `render` groups on the Jetson: GPU/CUDA work without root |
| `lab-shared` | 3003 | Read/write in `/srv/lab/shared` |
| `ssh-restricted` | 3004 | No TCP/agent/X11 forwarding, no tunnels (sshd `Match Group`) |

```
# /etc/ssh/sshd_config.d/10-hardening.conf
AllowGroups ssh-users

# end of /etc/ssh/sshd_config (a Match block must come last, see section 3)
Match Group ssh-restricted
    AllowTcpForwarding no
    AllowAgentForwarding no
    X11Forwarding no
    PermitTunnel no
```

### Roles (Ansible only)

| Role | Who | Groups | Extras | UID range |
|---|---|---|---|---|
| `admin` | the lab owner only | `ssh-users`, `lab-admins`, `gpu`, `lab-shared` | — | existing |
| `member` | friends & family | `ssh-users`, `gpu`, `lab-shared` | rootless Podman for their own containers (no `docker` group) | 5001–5099 |
| `guest` | recruiters / visitors | `ssh-users`, `ssh-restricted` | account **expires** (`expires_on`, required), CPU/memory limits | 5101–5199 |

Why 5001+:

- 1000–1999 is what `adduser` assigns automatically.
- 2000–2009 on the Jetson belongs to NVIDIA's service accounts (`vst`, `emdx`,
  `ingress`, `redis`, `deepstream`, `genai`, …, all `nologin`).

5001/5101 and GIDs 3000–3004 were checked free on every node.

### Pre-check: existing accounts (read-only)

Before rolling anything out, list the regular accounts and confirm the ID
ranges are free:

```bash
H='raspberrypi,nvidia-jetson-orin-nx,'
ansible all -i "$H" -u polcarboni -m command -a 'id polcarboni'
ansible all -i "$H" -u polcarboni -m shell -a "getent passwd | awk -F: '\$3>=1000 && \$3<60000 {print \$1, \$3, \$7}'; echo ---; getent passwd 5001 5101; getent group 3000 3001 3002 3003 3004; true"
```

> Ansible reports `CHANGED` for every `command`/`shell` run, because it can't know
> what a raw command did. A non-zero exit code (e.g. `which` finding nothing)
> shows as `FAILED`. End read-only checks with `; true`.

Findings (2026-11-18):

| | Pi | Jetson |
|---|---|---|
| `polcarboni` UID | **1001** (→ 1000 on 2026-11-20) | **1000** |
| Other login accounts | none | `user` (1001, `/bin/bash`) |
| `docker` group | missing (no Docker) | 994 |
| `video` / `render` GID | 44 / 992 | 44 / 104 (referenced by name, so fine) |
| `/home/polcarboni` | `700` | `750` (to be set to `700`) |
| Podman | not installed | not installed |

**Admin UID:** Ansible manages `polcarboni` by name and never changes its
UID; all new accounts get fixed UIDs. The admin UID was different on the two
nodes and was aligned by hand on 2026-11-20 (Pi 1001 → 1000, now 1000
everywhere). Keep it identical when a node is (re)installed, before any shared
storage (NFS, shared disks, rsync with numeric owners).

When `AllowGroups ssh-users` is applied, accounts outside that group lose SSH
access. They can still log in at the device's own console if they have a
password.

**Unknown accounts: check, then lock.** The Jetson had a login account `user`
(created 2026-11-15, password set, never logged in, an empty root-owned
`~/.ssh`). Nobody remembered creating it, so it was locked rather than
deleted, which can be undone and keeps the files:

```bash
sudo passwd -S <user>                  # P = password, L = locked, NP = none
lastlog -u <user>                      # ever logged in?
sudo ls -la /home/<user>/.ssh          # any authorized_keys?
sudo grep -hE 'useradd|adduser' /var/log/auth.log*   # who created it (logs rotate after a few weeks)

sudo usermod -L -e 1 <user>            # lock: no password, no login, account expired
sudo usermod -U -e '' <user>           # undo
```

### Workspaces

| Path | Owner / mode | Access | Purpose |
|---|---|---|---|
| `/home/<user>` | user, `0700` | owner only | Private home (set explicitly; some distros default to `0750`/`0755`) |
| `/srv/lab/shared` | `root:lab-shared`, `2770` | admin + members | Collaboration; setgid keeps new files in the group; invisible to guests |
| `/srv/lab/showcase` | `root:lab-admins`, `2775` | everyone reads, admin writes | What guests should see: demos, notebooks, portfolio pointers |
| `/srv/ml/models` (Jetson) | `root:gpu`, `2775` | GPU users read, admin curates | Shared model weights, so there's one copy instead of one per user |

### Network level (Tailscale)

People join by **invitation to the tailnet**: no device sharing, nothing
exposed outside the VPN ([ADR 0004](../adr/0004-access-for-others-via-tailnet-invite.md)).
The newcomer's steps: [joining the lab](joining-the-lab.md).

**Now:** the default policy is still in place, so every tailnet user can reach
every device and port. Accepted while only trusted people are invited; tracked
in [current development](../current-development.md).

Linux groups protect what happens *after* login. They don't protect network
services (web apps, databases, the Ollama API). The planned policy limits
**ports, not devices**:

| Role | Devices | Ports |
|---|---|---|
| `admin` | all | all |
| `member` | all | all (trusted) |
| `guest` | lab nodes | `22` only (+ showcase port if a web demo exists) |

Apply this policy **before inviting anyone who isn't fully trusted, or before
the first service goes live**.

## 3. Files

```
ansible/
├── ansible.cfg                  # run ansible from this folder
├── inventory.ini                # nodes (Tailscale names); [gpu_nodes] = Jetson
├── site.yml                     # the playbook
├── users.example.yml            # template for the real user list
├── group_vars/all/
│   ├── main.yml                 # groups, roles, UID ranges, workspaces (committed)
│   └── users.yml                # real users (GITIGNORED)
├── keys/<name>.pub              # users' public keys (GITIGNORED)
└── templates/10-hardening.conf.j2
```

**Privacy:** the repo is public. Names of friends, family and recruiters, and
their keys, stay in the two gitignored locations and never get committed.

What `site.yml` does, in order:

1. **Validates** the user list: an admin exists, the role is known, the UID
   is inside the role's range, and guests have `expires_on`.
2. Creates the **capability groups** with fixed GIDs.
3. Creates/updates **accounts**: role groups, plus `docker`/`video`/`render`
   where they exist on the node. For the admin, groups are only added, so
   existing ones (`sudo`, `adm`, …) stay. For everyone else, membership is
   exact. `state: absent` deletes the account (the home folder is kept).
   Guests get `expires_on` as the account expiry date (they can't log in from
   that day on).
4. Home folders set to `0700`.
5. **SSH keys, exclusive:** `authorized_keys` contains exactly the lines in
   `keys/<name>.pub`; any other key is removed.
6. Guest **CPU/memory limits**: a drop-in for the systemd slice of the guest's
   UID (`/etc/systemd/system/user-<uid>.slice.d/`). Removed again when the
   guest gets `state: absent`.
7. **Workspaces**: first the parents `/srv/lab` and `/srv/ml` (`root`, `0755`),
   then the folders inside (`/srv/ml` only on GPU nodes).
8. **Podman + uidmap**, only once members exist.
9. `/etc/sudoers.d/lab-admins` (checked with `visudo`).
10. **Lockout guard:** stops before touching sshd unless every admin is in
    `ssh-users`.
11. `10-hardening.conf` with `AllowGroups ssh-users` (checked with `sshd -t`),
    plus the `Match Group ssh-restricted` block at the **end of
    `sshd_config`**. A `Match` inside a drop-in would also apply to the main
    config lines after the `Include`. sshd is reloaded, not restarted.

### Set up the private files (once)

```bash
cd ~/home-lab/ansible
cat > group_vars/all/users.yml <<'EOF'
lab_users:
  - name: polcarboni
    role: admin
EOF
cp ~/.ssh/id_ed25519.pub keys/polcarboni.pub
git status --short    # neither file may appear here
```

## 4. Dry run (changes nothing)

A dry run connects to every node, compares the current state with the
playbook and prints what it **would** change. Run all commands from
`~/home-lab/ansible`, otherwise `ansible.cfg` and the inventory aren't found
(`Could not match supplied host pattern, ignoring: lab`).

```bash
cd ~/home-lab/ansible
tailscale status | grep -E 'raspberrypi|jetson'   # both online (no "offline")
ssh-add -l || ssh-add ~/.ssh/id_ed25519
ansible lab -m ping                               # SUCCESS / pong for both
ansible-playbook site.yml --check --diff -K       # -K: sudo password (BECOME password)
```

How to read it:

| Output | Meaning |
|---|---|
| `ok` | Already as described, nothing to do |
| `changed` + diff | Would change; `-` lines are removed, `+` lines are added |
| `skipping` | Not relevant here (e.g. no guests yet) |
| `failed` + `...ignoring` | Expected in a dry run only (see below) |
| `failed` without `ignoring` | A real problem: stop |

**Expected errors in a dry run.** In `--check` mode the groups and new users are
only created on paper, so tasks that need them fail with `Group … does not
exist` or `Either user must exist …`. These tasks have
`ignore_errors: "{{ ansible_check_mode }}"`: they show `...ignoring` in a dry
run, and still stop a real run.

**Check before applying:**

- **SSH keys:** no `-` line with a key you still need. `exclusive: true`
  removes every key that isn't in `keys/<name>.pub`.
- **sshd drop-in:** the only change is `-AllowUsers polcarboni` /
  `+AllowGroups ssh-users`.
- **Recap:** `unreachable=0 failed=0`.

## 5. Apply and verify

Applying changes sshd and sudo, so follow the safety rules: keep a root session
open on every node, apply, then test from a **new** session.

```bash
# terminal 2 and 3: safety sessions, keep them open until the tests pass
ssh raspberrypi              # then: sudo -i
ssh nvidia-jetson-orin-nx    # then: sudo -i

# terminal 1
ansible-playbook site.yml --diff -K
ansible-playbook site.yml --diff -K      # a second time: must show changed=0
```

On the first run, the **lockout guard** must be `ok` (the admin is in
`ssh-users`) before the sshd tasks run. The recap must show `failed=0`.

**Tests, from a new terminal** (do the same for `nvidia-jetson-orin-nx`):

| Must work | Expected |
|---|---|
| `ssh raspberrypi 'id'` | groups include `ssh-users`, `lab-admins`, `gpu`, `lab-shared` |
| `ssh -t raspberrypi 'sudo -k; sudo whoami'` | asks for the password, prints `root` |
| `ansible lab -b -K -m shell -a 'sshd -T \| grep -i allowgroups'` | `allowgroups ssh-users` |

| Must be refused | Expected |
|---|---|
| `ssh -o PubkeyAuthentication=no -o PreferredAuthentications=password raspberrypi` | `Permission denied (publickey)` |
| `ssh root@raspberrypi` | `Permission denied (publickey)` |

**Rollback** (from the open root session):

```bash
sed -i 's/^AllowGroups ssh-users/AllowUsers polcarboni/' /etc/ssh/sshd_config.d/10-hardening.conf
sshd -t && systemctl reload ssh
rm /etc/sudoers.d/lab-admins          # only if sudo is the problem
```

This puts back the old SSH rule; password login stays off. The groups and
folders can stay.

> **sudo seems not to ask on the Pi?** Raspberry Pi OS sets
> `Defaults timestamp_type=global`: after one sudo password, every session of
> the same user (also Ansible's) skips the prompt for a few minutes. Test with
> `sudo -k` first.

## 6. Add a user

1. Get the person's **public** key (one line starting with `ssh-ed25519`) and
   compare its fingerprint with theirs over a second channel (phone, message):
   they run `ssh-keygen -lf ~/.ssh/id_ed25519.pub`.
2. Write the entry and the key with the helper (from `~/home-lab`):

   ```bash
   scripts/lab-requests.py --add                # asks name, role, key, days; ? = help
   scripts/lab-requests.py --add bob --role guest --days 30 --key bob.pub
   scripts/lab-requests.py --add bob --role guest --days 30 \
       --key 'ssh-ed25519 AAAA… bob@laptop'     # the pasted line works too
   ```

   | Input | Rule |
   |---|---|
   | Name | Linux user name: lowercase letters, digits, `-`; not already in `users.yml` |
   | Role | `member`, `guest` or `admin` (admin: type the name again to confirm) |
   | Key | The pasted line or a `.pub` file; exactly one valid public key |
   | Days | End date = today + days (1–366); required for guests, optional otherwise |

   It picks the next free UID of the role (admin: the member range), shows the
   key's fingerprint and the lines it would add, and writes only after `y`:
   `users.yml` (old one kept as `users.yml.bak`) and `keys/<name>.pub`. Three
   wrong answers to one question stop it; nothing is written.
3. `git status --short` must not list either file.
4. Dry run, then apply (sections 4–5): the dry run must show changes only for
   the new person. sshd doesn't change when a user is added, so no safety
   sessions are needed. Then refresh the users page:
   `ansible-playbook users-snapshot.yml -K`.
5. **Admin only:** set their password on each node (sudo asks for it; a new
   account has none): `ssh -t <node> 'sudo passwd <name>'`. Admin on the lab
   pages is separate: `group:admins` in the [Tailscale policy](tailscale-access-policy.md).

By hand instead: an entry in `group_vars/all/users.yml` (see
`users.example.yml`; members and guests need a free `uid` from their range,
guests `expires_on`) and the key in `keys/<name>.pub`, one key per line.

**Test a guest** (from the laptop, with the guest's key):

```bash
h=raspberrypi
LT="ssh -i ~/.ssh/<guestkey> -o IdentitiesOnly=yes <guest>@$h"
$LT 'id'                                     # only ssh-users, ssh-restricted
$LT 'ls /srv/lab/showcase && echo ok'        # ok
$LT 'ls /srv/lab/shared'                     # Permission denied
ssh -i ~/.ssh/<guestkey> -o IdentitiesOnly=yes -W localhost:22 <guest>@$h   # administratively prohibited
$LT 'systemctl show user-$(id -u).slice -p CPUQuotaPerSecUSec -p MemoryMax'  # 500ms, 2147483648
ssh -t $h 'sudo -l -U <guest>'               # not allowed to run sudo
ssh -t $h 'sudo chage -l <guest> | grep "Account expires"'
```

`IdentitiesOnly=yes` makes ssh offer only that key, not the admin's.

`sudo -l -U <guest>` must say **not allowed**. If it lists commands, a
pre-existing sudo rule applies to everyone (e.g. `ALL ALL=NOPASSWD: …`). Find
it with `sudo grep -rn 'ALL ALL' /etc/sudoers /etc/sudoers.d`.

## 7. Remove a user

1. Add `state: absent` to the user's entry, then apply. The account and its
   guest limits are removed on every node; the home folder is kept.
2. Check: the login is refused, and `getent passwd <name>` is empty.
3. Later, once nothing in it is needed: `sudo rm -rf /home/<name>` on each
   node and delete `keys/<name>.pub`. **Keep the entry** in `users.yml` with
   `state: absent`: its UID then stays taken. Deleting the entry frees the
   UID, and `--add` would give it to the next person, who would own any files
   the old one left behind (Linux stores the number, not the name).

A complete removal (data outside the home, running processes, VPN) is planned:
[user removal plan](../plans/user-removal.md).

An expired guest can no longer log in, but the account still exists until it
is removed this way.

## 8. Editing sudo rules by hand

Never edit `/etc/sudoers` directly: a syntax error breaks sudo for everyone.
With a root session open:

```bash
cp /etc/sudoers /root/sudoers.bak             # rollback copy
cp /etc/sudoers /root/sudoers.new             # edit this one
sed -i '<line>s/^ALL ALL=/polcarboni ALL=/' /root/sudoers.new
diff /etc/sudoers /root/sudoers.new           # only the intended line
visudo -cf /root/sudoers.new                  # parsed OK
cp /root/sudoers.new /etc/sudoers && visudo -c   # cp keeps owner and mode
```

Rollback: `cp /root/sudoers.bak /etc/sudoers && visudo -c`.
