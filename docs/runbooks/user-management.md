# Runbook: user and group management (Ansible)

Goal: every person has their **own Linux account**, with the **same groups,
UID/GID and SSH keys on every node**, all defined in one file in this repo and
applied with one command. What a user may do is controlled by Linux groups
(`sudo`, docker, GPU access), not by Tailscale.

Related: [ADR 0003](../adr/0003-central-user-management-ansible.md),
[SSH access runbook](ssh-access.md).

Status: in progress. Step 1 is done; the rest is filled in as it is built.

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
# added to /etc/ssh/sshd_config.d/10-hardening.conf
AllowGroups ssh-users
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
| `guest` | recruiters / visitors | `ssh-users`, `ssh-restricted` | account **expires** (default 30 days), CPU/memory limits | 5101–5199 |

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
| `polcarboni` UID | **1001** | **1000** |
| Other login accounts | none | `user` (1001, `/bin/bash`) |
| `docker` group | missing (no Docker) | 994 |
| `video` / `render` GID | 44 / 992 | 44 / 104 (referenced by name, so fine) |
| `/home/polcarboni` | `700` | `750` (to be set to `700`) |
| Podman | not installed | not installed |

**Known exception:** the admin account `polcarboni` keeps its existing,
different UIDs. Ansible manages it by name and doesn't change its UID. All
new accounts get fixed UIDs. Align the UIDs (Pi 1001 → 1000, which is free)
before introducing shared storage (NFS, rsync with numeric owners).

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

### Network level (Tailscale), planned

Linux groups protect what happens *after* login. They don't protect network
services (web apps, databases, the Ollama API). Tailscale should limit **ports,
not devices**:

| Role | Devices | Ports |
|---|---|---|
| `admin` | all | all |
| `member` | all | all (trusted) |
| `guest` | all shared devices | `22` only (+ showcase port if a web demo exists) |

Guests are added by **sharing devices with them** (they appear as
`autogroup:shared` in the policy), not by inviting them as tailnet users.
Apply this policy **before the first guest is added or the first service goes
live**.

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
6. Guest **CPU/memory limits** (a systemd slice per UID).
7. **Workspaces** in `/srv/lab/…` and `/srv/ml/models` (GPU nodes only).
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

## 4. Dry run

_Next step._
