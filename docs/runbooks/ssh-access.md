# Runbook: SSH access to lab nodes

Applies to: Raspberry Pi 5 (`raspberrypi`) and Jetson Orin NX
(`nvidia-jetson-orin-nx`). Both use the same `10-hardening.conf` drop-in.
Related: [ADR 0002](../adr/0002-ssh-key-only-authentication.md),
[ADR 0001](../adr/0001-tailscale-for-remote-access.md).

> **Today (2026-12-14):** sections 3–6 are the first, manual setup (2026-11-18).
> Since then **Ansible** manages it: the drop-in uses `AllowGroups ssh-users`
> ([ADR 0003](../adr/0003-central-user-management-ansible.md)), the SSH keys come
> only from `ansible/keys/<name>.pub` (`exclusive`: a key added by hand is removed
> at the next run), and the firewall accepts port 22 on `tailscale0` only
> ([ADR 0005](../adr/0005-host-firewall-nftables.md)). Accounts and keys:
> [user management runbook](user-management.md).

## Hosts

| Alias | Tailscale (MagicDNS) | Tailscale IP | User |
|---|---|---|---|
| `raspberrypi` | `raspberrypi.tailXXXXXX.ts.net` | `100.64.0.2` | `polcarboni` |
| `nvidia-jetson-orin-nx` | `nvidia-jetson-orin-nx.tailXXXXXX.ts.net` | `100.64.0.3` | `polcarboni` |

**Name resolution:** use the Tailscale short names in the table above
(`raspberrypi`, `nvidia-jetson-orin-nx`), mapped to the full MagicDNS name in
`~/.ssh/config`:

- At home the router's DNS may answer the short name first (e.g.
  `raspberrypi.home`, LAN IPv6), so the connection would go over the LAN. Since
  the firewall (2026-11-20) that path is **dropped**. Fix: a `~/.ssh/config`
  entry per node with `HostName <node>.tailXXXXXX.ts.net`
  ([host firewall runbook, section 2](host-firewall.md#2-before-you-start-names-must-go-through-tailscale)).
- **Avoid `.local` names** (e.g. `NVIDIA-Jetson-Orin-NX.local`). They are
  resolved by mDNS, which asks the devices on the local network, so they
  **only work on the home Wi-Fi**. Away from home they fail with
  `Could not resolve hostname`.
- The first SSH connection under a new name asks you to confirm the host key
  again, even for a known host. Check the fingerprint and accept it.
  Non-interactive tools such as Ansible can't answer that prompt, so connect
  once with plain `ssh` first.

Pi host key: `ED25519 SHA256:R/j+SEFM…` (truncated here; the full value lives in
`~/.ssh/known_hosts`, and `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` prints it on the
Pi). If SSH ever shows a different fingerprint, stop and investigate before typing `yes`.

> Addresses, tailnet name and fingerprints in this repo are placeholders or
> truncated; substitute your own.

## 1. Check current state

On the node, print the *effective* config (all files merged):

```bash
sudo sshd -T | grep -Ei '^(passwordauthentication|pubkeyauthentication|kbdinteractiveauthentication|permitrootlogin|allowusers|listenaddress|port) '
ls -la /etc/ssh/sshd_config.d/
```

> **Gotcha:** for most options sshd keeps the **first** value it reads.
> `/etc/ssh/sshd_config` includes `sshd_config.d/*.conf` at the top, in
> alphabetical order. Raspberry Pi OS / cloud-init ships
> `50-cloud-init.conf` with `PasswordAuthentication yes`, so a hardening
> drop-in must sort before it (e.g. `10-hardening.conf`).

From the laptop, list the auth methods the server offers, without logging in:

```bash
ssh -o BatchMode=yes -o PreferredAuthentications=none polcarboni@raspberrypi.tailXXXXXX.ts.net true
# "Permission denied (publickey,password)": passwords still accepted
# "Permission denied (publickey)":          key-only
```

## 2. Generate a client key (once per client machine)

```bash
ssh-keygen -t ed25519 -a 100 -C "$USER@$(hostname -s) $(date +%F)" -f ~/.ssh/id_ed25519
ssh-add ~/.ssh/id_ed25519      # cache in agent (GNOME keyring on the laptop)
ssh-add -l                     # confirm fingerprint
```

- Always use a passphrase; the agent makes it painless.
- One key per client machine, never copied between machines, so each one can be
  revoked on its own.

### Authorised client keys

| Client | Fingerprint | Added |
|---|---|---|
| HP ProBook 450 G7 | `SHA256:0IEG6N0k…` | 2026-11-18 |

Today this list is `ansible/keys/polcarboni.pub` (gitignored).

## 3. Install a client key on a node

While password auth is still enabled:

```bash
ssh-copy-id -i ~/.ssh/id_ed25519.pub polcarboni@raspberrypi
```

Then on the node, check that the fingerprint matches the client's `ssh-add -l`:

```bash
ssh-keygen -lf ~/.ssh/authorized_keys
ls -la ~/.ssh        # ~/.ssh must be 700, authorized_keys 600
```

No client `~/.ssh/config` entry is needed: OpenSSH tries `~/.ssh/id_ed25519`
by default.

### Verify key login (before disabling passwords!)

```bash
# client: must succeed without a password prompt
ssh -o PasswordAuthentication=no -o KbdInteractiveAuthentication=no polcarboni@raspberrypi 'echo KEY-LOGIN-OK'
# node: the login must appear as publickey with the expected fingerprint
sudo journalctl -u ssh --since "10 min ago" --no-pager | grep -E 'Accepted (publickey|password)'
```

After password auth is disabled, `ssh-copy-id` from a *new* client no longer
works. Instead, send the new client's `.pub` file to an already-authorised
machine and append it from there:

```bash
# on an already-authorised client
ssh polcarboni@raspberrypi 'cat >> ~/.ssh/authorized_keys' < new-client.pub
```

Then add the new key to the [table above](#authorised-client-keys).
*Today: add it to `ansible/keys/<name>.pub` and run the playbook instead
([user management](user-management.md)); a key appended by hand is removed.*

## 4. Harden sshd (key-only)

Before you start: key login must already work (section 3), and **one SSH
session to the node stays open** until the checks below pass.

On the node:

```bash
sudo tee /etc/ssh/sshd_config.d/10-hardening.conf >/dev/null <<'EOF'
# Managed by home-lab, see docs/adr/0002-ssh-key-only-authentication.md
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no
AllowUsers polcarboni
EOF
sudo sshd -t && echo CONFIG-OK        # never reload on a syntax error
sudo systemctl reload ssh             # existing sessions stay alive
sudo sshd -T | grep -Ei '^(passwordauthentication|kbdinteractiveauthentication|permitrootlogin|allowusers) '
```

From a **new** terminal on the client:

```bash
ssh polcarboni@raspberrypi 'echo KEY-LOGIN-OK'                                # must succeed
ssh -o BatchMode=yes -o PreferredAuthentications=none polcarboni@raspberrypi true  # expect: Permission denied (publickey).
ssh -o PubkeyAuthentication=no polcarboni@raspberrypi true                    # expect: Permission denied (publickey).
ssh -o BatchMode=yes root@raspberrypi true                                    # expect: Permission denied (publickey).
```

Only close the old session once all four checks behave as expected.

**Roll back** (from the still-open session):

```bash
sudo rm /etc/ssh/sshd_config.d/10-hardening.conf && sudo systemctl reload ssh
```

## 5. Remove (revoke) a client key

Lost laptop, retired machine, or a key you can't account for:

```bash
# on the node: list keys with line numbers and fingerprints
ssh-keygen -lf ~/.ssh/authorized_keys
cp ~/.ssh/authorized_keys ~/.ssh/authorized_keys.$(date +%F).old
# delete by the comment that identifies the key
sed -i '/polcarboni@old-machine/d' ~/.ssh/authorized_keys
ssh-keygen -lf ~/.ssh/authorized_keys     # confirm it's gone
rm ~/.ssh/authorized_keys.*.old           # don't leave revoked keys lying around
```

*Today: remove it from `ansible/keys/<name>.pub` and run the playbook
([user management](user-management.md)).* Then remove its row from the
[table above](#authorised-client-keys). If the
node is already locked down and the revoked key was your only one, add a new
key first (section 3) **before** deleting the old one.

## 6. Add another user

With Ansible: [user management runbook, section 6](user-management.md#6-add-a-user)
(SSH is allowed to the group `ssh-users`, not to single names).

## 7. Locked out: recovery

Password login is off, so SSH is the only way in remotely. If no
authorised key works:

1. **Another authorised client?** Use it to fix `authorized_keys`.
2. **Physical console:** plug in a keyboard and monitor, log in locally (local
   password login is unaffected), and fix `~/.ssh/authorized_keys`, or
   temporarily remove `10-hardening.conf` and reload.
3. **Offline edit:** shut the Pi down, mount its boot media on another
   machine, and edit `/home/polcarboni/.ssh/authorized_keys` or
   `/etc/ssh/sshd_config.d/10-hardening.conf`.

Keep the local account password set and written down somewhere safe. It's
no longer used for SSH, but it's what gets you into the console and `sudo`.

## 8. Check internet exposure of port 22

sshd listens on all interfaces, and nodes have public IPv6 addresses. Since
2026-11-20 the host firewall accepts port 22 on `tailscale0` only, so this is an
extra check of the router's IPv6 firewall. Re-check after router or ISP
changes. Last verified **2026-11-18: not exposed**.

1. On the node, list public addresses and capture traffic from outside the home
   prefix:
   ```bash
   ip -6 addr show scope global          # test each 2xxx: address; ignore fd7a: (Tailscale)
   sudo tcpdump -ni any 'ip6 and tcp dst port 22 and not src net 2001:db8:abcd:1::/64'
   ```
2. From **outside** the LAN (an online IPv6 port checker, or a device with IPv6
   on mobile data with Tailscale off):
   - **Positive control first:** `2001:4860:4860::8888` port `443` must show as
     open, otherwise the tool can't test IPv6.
   - Then the node's address on port `22`.
3. Read the result:

| Checker | tcpdump | Verdict |
|---|---|---|
| no answer / filtered | nothing | ✅ not exposed |
| open | packets from a foreign address | ❌ exposed: enable the router's IPv6 firewall, or restrict port 22 with nftables to the LAN + `tailscale0` |

The home prefix (`2001:db8:abcd:1::/64`) is assigned by the ISP and can
change; update the filter if it does.

## Troubleshooting

| Symptom | Check |
|---|---|
| Still asked for a password | `ssh -v …`: is the key offered? `ssh-add -l`: is it loaded? |
| `Permission denied (publickey)` with the right key | On the node: `ls -la ~/.ssh` (must be `700`/`600`, owned by the user); `sudo journalctl -u ssh -n 50` |
| Unsure which path you used | `sudo journalctl -u ssh \| grep Accepted`: a `100.x` source is Tailscale, a global IPv6 (`2xxx:`) or `192.168.` source is the LAN |
| Settings not applied | `sudo sshd -T`: a file sorting earlier in `sshd_config.d/` may set the option first |
