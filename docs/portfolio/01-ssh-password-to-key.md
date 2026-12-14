# From password to key-only SSH on the Raspberry Pi

**Goal:** replace password logins to the Raspberry Pi 5 with Ed25519 key
authentication, then turn password login off on the server, without locking
myself out.

**Sides:** 💻 laptop (HP ProBook, Ubuntu, OpenSSH 9.6p1) → 🍓 Pi (Debian 13,
OpenSSH 10.0p2), connected over Tailscale.

> **Redaction note:** public IPv6 addresses are replaced with the documentation
> range `2001:db8::/32`, Tailscale IPs with `100.64.0.x`, the tailnet name with
> `tailXXXXXX`, and keys/fingerprints are truncated. Everything else is real output.

## 0. Starting point (read-only probes from the laptop)

💻 Which auth methods does the Pi accept?

```console
$ ssh -o BatchMode=yes -o PreferredAuthentications=none polcarboni@raspberrypi true
polcarboni@raspberrypi: Permission denied (publickey,password).
```

💻 Do I have a key? No, only an unrelated cloud key:

```console
$ ls ~/.ssh
authorized_keys  config  known_hosts  known_hosts.old  runpod
```

💻 Where does `raspberrypi` actually go?

```console
$ getent hosts raspberrypi
2001:db8:abcd:1::10 raspberrypi.home     # router DNS, LAN IPv6
$ resolvectl query raspberrypi
raspberrypi: 100.64.0.2 -- link: tailscale0                # Tailscale MagicDNS
```

Finding: `ssh raspberrypi` was resolving through the router to the LAN IPv6
address, not over Tailscale. The SSH alias needs to point at the MagicDNS
FQDN.

## 1. Baseline: logging in with a password

💻 Force password auth over Tailscale:

```console
$ ssh -o PubkeyAuthentication=no polcarboni@raspberrypi.tailXXXXXX.ts.net
The authenticity of host 'raspberrypi.tailXXXXXX.ts.net (100.64.0.2)' can't be established.
ED25519 key fingerprint is SHA256:R/j+SEFM….
This host key is known by the following other names/addresses:
    ~/.ssh/known_hosts:4: [hashed name]
    ...
Are you sure you want to continue connecting (yes/no/[fingerprint])? yes
polcarboni@raspberrypi.tailXXXXXX.ts.net's password:
Linux raspberrypi 6.18.39+rpt-rpi-2712 #1 SMP PREEMPT Debian 1:6.18.39-1+rpt1 (2026-07-29) aarch64
Last login: Wed Nov 18 18:14:28 2026 from 2001:db8:abcd:1::20
```

The previous login came from a LAN IPv6 address, which confirms that the old
`raspberrypi` alias did not use Tailscale. The host key had already been
trusted under other names, so this is the same Pi, not a new machine.

🍓 Effective sshd config (`sshd -T` prints the merged result of all config files):

```console
$ sudo sshd -T | grep -Ei '^(passwordauthentication|pubkeyauthentication|kbdinteractiveauthentication|permitrootlogin|allowusers|listenaddress|port) '
port 22
listenaddress [::]:22
listenaddress 0.0.0.0:22
permitrootlogin without-password
pubkeyauthentication yes
passwordauthentication yes
kbdinteractiveauthentication no
$ ls -la /etc/ssh/sshd_config.d/
-rw------- 1 root root   27 Apr 21  2026 50-cloud-init.conf
$ ls -la ~/.ssh
-rw-------  1 polcarboni polcarboni    0 Nov 18 18:13 authorized_keys
-rw-------  1 polcarboni polcarboni  202 Nov 18 18:13 authorized_keys.bak
```

What this means:

| Setting | Value | Risk |
|---|---|---|
| `passwordauthentication` | `yes` | Anyone who can reach port 22 can try to guess passwords |
| `permitrootlogin` | `without-password` | Root can log in with a key; there's no need for that |
| `listenaddress` | all interfaces | sshd is reachable from the LAN and IPv6, not only Tailscale |
| `allowusers` | (unset) | Any local account can log in |
| `authorized_keys` | empty | No key login possible yet |

🍓 Why password auth was on, and what was left over:

```console
$ sudo cat /etc/ssh/sshd_config.d/50-cloud-init.conf
PasswordAuthentication yes
$ cat ~/.ssh/authorized_keys.bak
ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAA…(redacted) hp-probook
ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAA…(redacted) polcarboni@HP-ProBook-450-G7
```

- cloud-init's drop-in explicitly turns passwords on. Since sshd keeps the
  first value it reads, any hardening drop-in must sort before `50-`.
- The backup held two **orphaned keys** from earlier attempts. Their private
  halves no longer exist on the laptop. A key you can't account for is a key you
  can't revoke, so I wiped `authorized_keys` and started from zero.

## 2. Generating a new key on the laptop

💻 Ed25519 with a passphrase. `-a 100` sets 100 KDF rounds, which makes
guessing the passphrase slow if the file is stolen. The comment names the
machine and date, so the key can be recognised in `authorized_keys` later.

```console
$ ssh-keygen -t ed25519 -a 100 -C "polcarboni@hp-probook-450-g7 $(date +%F)" -f ~/.ssh/id_ed25519
Generating public/private ed25519 key pair.
Enter passphrase (empty for no passphrase):
Your identification has been saved in /home/polcarboni/.ssh/id_ed25519
Your public key has been saved in /home/polcarboni/.ssh/id_ed25519.pub
The key fingerprint is:
SHA256:0IEG6N0k… polcarboni@hp-probook-450-g7 2026-11-18
```

💻 Load it into the agent, so I type the passphrase once per session:

```console
$ ssh-add ~/.ssh/id_ed25519
Identity added: /home/polcarboni/.ssh/id_ed25519 (polcarboni@hp-probook-450-g7 2026-11-18)
$ ssh-add -l
256 SHA256:0IEG6N0k… polcarboni@hp-probook-450-g7 2026-11-18 (ED25519)
$ ls -la ~/.ssh/id_ed25519*
-rw------- 1 polcarboni polcarboni 484 Nov 18 18:53 /home/polcarboni/.ssh/id_ed25519
-rw-r--r-- 1 polcarboni polcarboni 121 Nov 18 18:53 /home/polcarboni/.ssh/id_ed25519.pub
```

The private key is `600` (owner only); the public key can be world-readable.

## 3. Installing the public key on the Pi

💻 `ssh-copy-id` logs in with the password one last time and appends the
`.pub` line to `~/.ssh/authorized_keys` on the Pi, with the right permissions:

```console
$ ssh-copy-id -i ~/.ssh/id_ed25519.pub polcarboni@raspberrypi
/usr/bin/ssh-copy-id: INFO: Source of key(s) to be installed: "/home/polcarboni/.ssh/id_ed25519.pub"
/usr/bin/ssh-copy-id: INFO: attempting to log in with the new key(s), to filter out any that are already installed
/usr/bin/ssh-copy-id: INFO: 1 key(s) remain to be installed -- if you are prompted now it is to install the new keys
polcarboni@raspberrypi's password:

Number of key(s) added: 1
```

🍓 Check from the Pi side that exactly one key arrived, and that it is the right one:

```console
$ ls -la ~/.ssh
drwx------  2 polcarboni polcarboni 4096 Nov 18 18:13 .
-rw-------  1 polcarboni polcarboni  121 Nov 18 19:02 authorized_keys
-rw-------  1 polcarboni polcarboni  202 Nov 18 18:13 authorized_keys.bak
$ ssh-keygen -lf ~/.ssh/authorized_keys
256 SHA256:0IEG6N0k… polcarboni@hp-probook-450-g7 2026-11-18 (ED25519)
```

The fingerprint matches the one `ssh-keygen` printed on the laptop, so the key
arrived intact. `~/.ssh` is `700` and `authorized_keys` is `600`: with
`StrictModes` on (the default), sshd ignores an `authorized_keys` file that
other users can write to.

No client-side `~/.ssh/config` change was needed: `~/.ssh/id_ed25519` is one of
the filenames OpenSSH tries automatically, so `ssh polcarboni@raspberrypi` works
unchanged for any user with a key at the default path.

## 4. Proving the login uses the key

💻 Passwords are forbidden for this connection, so it can only succeed with a key:

```console
$ ssh -o PasswordAuthentication=no -o KbdInteractiveAuthentication=no polcarboni@raspberrypi 'echo KEY-LOGIN-OK; hostname'
KEY-LOGIN-OK
raspberrypi
$ ssh -v polcarboni@raspberrypi true 2>&1 | grep -E 'Offering public key|Server accepts key|Authenticated to'
debug1: Offering public key: /home/polcarboni/.ssh/id_ed25519 ED25519 SHA256:0IEG6N0k… agent
debug1: Server accepts key: /home/polcarboni/.ssh/id_ed25519 ED25519 SHA256:0IEG6N0k… agent
Authenticated to raspberrypi ([2001:db8:abcd:1::10]:22) using "publickey".
```

The key comes from the agent (`agent`), so the passphrase isn't asked again.

🍓 The server's auth log shows the switch from password to key:

```console
$ sudo journalctl -u ssh --since "30 min ago" --no-pager | grep -E 'Accepted (publickey|password)'
18:51:48 Accepted password for polcarboni from 100.64.0.1 port 44328 ssh2                 # step 1, via Tailscale
19:02:00 Accepted password for polcarboni from 2001:db8:abcd:1::20 port 60764 ssh2            # step 3, ssh-copy-id via LAN
19:06:50 Accepted publickey for polcarboni from 2001:db8:abcd:1::20 port 49288 ssh2: ED25519 SHA256:0IEG6N0k…
19:06:51 Accepted publickey for polcarboni from 2001:db8:abcd:1::20 port 34062 ssh2: ED25519 SHA256:0IEG6N0k…
```

Both network paths work: Tailscale (`100.64.0.1`) and the home LAN (IPv6).
The key works on either path, because sshd checks it against the user's
`authorized_keys`, whatever address the connection comes from.

At this point keys work **and passwords still work**. The next step removes
the password option.

## 5. Hardening sshd: key-only, no root, one user

Safety net: the existing Pi session stayed open the whole time. `systemctl
reload` doesn't drop existing sessions, so a mistake could be undone from
there.

🍓 A drop-in named `10-…` so it sorts **before** cloud-init's `50-…`. sshd
keeps the first value it reads, so this file wins even if cloud-init rewrites
its own file:

```console
$ sudo tee /etc/ssh/sshd_config.d/10-hardening.conf >/dev/null <<'EOF'
# Managed by home-lab, see docs/adr/0002-ssh-key-only-authentication.md
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no
AllowUsers polcarboni
EOF
$ sudo sshd -t && echo CONFIG-OK          # syntax check before touching the running daemon
CONFIG-OK
$ sudo systemctl reload ssh
$ sudo sshd -T | grep -Ei '^(passwordauthentication|kbdinteractiveauthentication|permitrootlogin|allowusers) '
permitrootlogin no
passwordauthentication no
kbdinteractiveauthentication no
allowusers polcarboni
$ rm ~/.ssh/authorized_keys.bak            # orphaned keys gone for good
$ ls -la ~/.ssh
-rw-------  1 polcarboni polcarboni  121 Nov 18 19:02 authorized_keys
```

💻 Checked from a **new** laptop terminal, before closing the old session:

```console
$ ssh polcarboni@raspberrypi 'echo KEY-LOGIN-OK'
KEY-LOGIN-OK
$ ssh -o BatchMode=yes -o PreferredAuthentications=none polcarboni@raspberrypi true
polcarboni@raspberrypi: Permission denied (publickey).        # was (publickey,password)
$ ssh -o PubkeyAuthentication=no polcarboni@raspberrypi true
polcarboni@raspberrypi: Permission denied (publickey).        # no password prompt at all
$ ssh -o BatchMode=yes root@raspberrypi true
root@raspberrypi: Permission denied (publickey).
```

## 6. Is port 22 reachable from the internet?

The README claims "no ports are exposed to the internet". sshd listens on all
interfaces, and the Pi has a globally routable IPv6 address, so the claim
only holds if the router blocks inbound IPv6. This needed testing from
**outside**: the phone had no IPv6 on mobile data, so I used an online IPv6 port
checker while capturing on the Pi.

🍓 Public addresses: only one; `fd7a:…` is Tailscale-internal:

```console
$ ip -6 addr show scope global
3: wlan0: ...
    inet6 2001:db8:abcd:1::10/64 scope global dynamic noprefixroute
4: tailscale0: ...
    inet6 fd7a:115c:a1e0::2/128 scope global
```

🍓 Capture any port-22 traffic from outside the home /64:

```console
$ sudo tcpdump -ni any 'ip6 and tcp dst port 22 and not src net 2001:db8:abcd:1::/64'
listening on any, link-type LINUX_SLL2 (Linux cooked v2), snapshot length 262144 bytes
                                   # (nothing captured during the test)
```

🌐 Online checker results:

| Target | Result | Purpose |
|---|---|---|
| `2001:4860:4860::8888` port 443 (Google DNS) | open | **Positive control**: shows the checker really tests over IPv6 |
| `2001:db8:abcd:1::10` port 22 (the Pi) | no answer | The real test |

**Conclusion:** the checker works over IPv6, the Pi gave no response, and no
packets reached the Pi. So the router silently drops inbound IPv6: port 22 can
only be reached from the home LAN and the tailnet. The README claim holds.

Lesson: an empty result proves nothing without a positive control. "No answer"
could just as well mean the tool never sent anything.

## Result

| | Before | After |
|---|---|---|
| Auth methods offered | `publickey,password` | `publickey` |
| `PasswordAuthentication` | `yes` (from cloud-init) | `no` (`10-hardening.conf` wins) |
| `PermitRootLogin` | `without-password` | `no` |
| `AllowUsers` | anyone | `polcarboni` |
| `authorized_keys` | empty + 2 orphaned keys in `.bak` | 1 key, known fingerprint, passphrase-protected |
| Client config | none needed | none needed (`ssh polcarboni@raspberrypi` unchanged) |
| Reachable from the internet | untested | no (router drops inbound IPv6; verified with a positive control) |

## What I learned

- **Check the effective config, not the files.** `sshd -T` showed
  `passwordauthentication yes` even though I hadn't set it anywhere. It came from
  `50-cloud-init.conf`.
- **Drop-in order matters.** For most options sshd keeps the first value it
  reads, so a hardening file has to sort before the vendor files.
- **Know which network path you're on.** `raspberrypi` resolved to the home
  network at home and to Tailscale away from home. Both work, but only the
  server log (`Accepted … from <address>`) shows which one a login used.
- **Never lock yourself out.** Verify the key, keep a session open,
  `sshd -t` before `reload`, test from a new session, and only then close the
  old one.
- **Clean up keys you can't account for.** Every line in `authorized_keys`
  should map to a known machine and fingerprint.

## Later

- 2026-11-19: `AllowUsers` became `AllowGroups ssh-users`, managed by Ansible
  ([write-up 02](02-users-groups-ansible.md)).
- 2026-11-20: the host firewall accepts SSH on `tailscale0` only, so the home
  network path above no longer works. The short names now need a
  `~/.ssh/config` entry with the full `…ts.net` name
  ([host firewall runbook](../runbooks/host-firewall.md), section 2).
