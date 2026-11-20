# Runbook: host firewall (nftables)

Goal: every node drops all inbound traffic except a short allow list. SSH is
reachable **only through Tailscale**, never from the home Wi-Fi or the internet.

Related: [ADR 0005](../adr/0005-host-firewall-nftables.md),
[Pi notes](../../hosts/pi/README.md), [Jetson notes](../../hosts/jetson/README.md).

Status: applied on the Raspberry Pi (2026-11-20). Jetson: to do.

## 1. How it works

| Part | Where | What |
|---|---|---|
| Rules | `ansible/files/firewall/<node>.nft` → `/etc/nftables.d/lab.nft` | One table `inet lab` (IPv4 + IPv6), chain `input`, `policy drop` |
| Loader | `ansible/templates/lab-firewall.service.j2` → `lab-firewall.service` | Loads the table at boot, before the network. `stop` deletes the table |
| Playbook | `ansible/firewall.yml` | Installs both, validates with `nft -c`, enables the service |
| Hosts | `[firewall]` group in `ansible/inventory.ini` | Nodes that have a rule file |

Only our own table is touched. Tailscale (and Docker on the Jetson) keep their
own tables. A packet has to pass every table, so a drop in ours is final.
The distribution's `nftables.service` is **not** used: it starts with
`flush ruleset`, which would also delete Tailscale's rules.

Allowed inbound (Pi):

| Traffic | From |
|---|---|
| Replies to connections the node started | anywhere |
| Loopback | the node itself |
| ICMP / ICMPv6 | anywhere (IPv6 needs ICMPv6) |
| UDP 41641 (Tailscale tunnel) | anywhere |
| DHCP (68), DHCPv6 (546, link-local), mDNS (5353) | home LAN interfaces only |
| SSH (22) | `tailscale0` only |

Everything else is dropped. Broadcast/multicast chatter from other LAN devices
is dropped silently (counter `lan chatter`); other drops are logged with the
prefix `lab-drop:` (max 5/min) and counted (counter `dropped`).

## 2. Before you start: names must go through Tailscale

The firewall allows SSH only on `tailscale0`. If a short name like
`raspberrypi` resolves through the home router (`raspberrypi.home`, a LAN or
public IPv6 address), SSH and Ansible take the Wi-Fi path and are **dropped**.
The laptop asks the router and Tailscale in parallel and takes the first
answer, so it can happen at random.

Fix (laptop, `~/.ssh/config`, private): map each short name to the full
MagicDNS name, which only Tailscale knows:

```
Host raspberrypi
  HostName raspberrypi.tailXXXXXX.ts.net
  User polcarboni
```

Check: `ssh -G raspberrypi | grep '^hostname'` shows the `…ts.net` name.

## 3. First time on a node: manual test with automatic undo

Keep one SSH session open the whole time (session A).

```bash
scp ~/home-lab/ansible/files/firewall/<node>.nft <node>:~/      # laptop
sudo nft -c -f ~/<node>.nft                                     # check only, no output = OK
sudo systemd-run --on-active=180 --unit=lab-fw-undo /usr/sbin/nft delete table inet lab \
  && sudo nft -f ~/<node>.nft && echo LOADED                    # undo in 3 min, then load
```

Within 3 minutes, from the laptop (use the `100.64.0.x` address, not the
name, so name resolution can't confuse the result):

| Test | Expected |
|---|---|
| `ssh <node> hostname` | the host name |
| `nc -zv -w 3 <tailscale-ip> 22` | `succeeded` |
| `nc -zv -w 3 <lan-ip> 22` | `timed out` (SSH via Wi-Fi blocked) |
| `nc -zv -w 3 <tailscale-ip> 111` | `timed out` (was `refused`: dropped, not closed) |
| `tailscale ping <node>` | `pong … via …` |

All pass → keep it: `sudo systemctl stop lab-fw-undo.timer`.
Anything fails → do nothing; the table is removed after 3 minutes (or
`sudo nft delete table inet lab` in session A).

If `systemd-run` says the unit already exists: `sudo systemctl reset-failed 'lab-fw-undo*'`.

## 4. Make it permanent (Ansible)

From `~/home-lab/ansible`:

```bash
ansible-playbook firewall.yml --check --diff -K   # dry run; the last task fails the
                                                  # very first time (unit not there yet)
ansible-playbook firewall.yml --diff -K           # apply
```

Verify on the node:

```bash
systemctl is-enabled lab-firewall        # enabled
systemctl is-active lab-firewall         # active
sudo nft list chain inet lab input       # rules + counters
sudo journalctl -k --since "10 min ago" | grep lab-drop
```

Reboot test: `sudo reboot`, then repeat the tests of section 3: the table
must be back by itself. A second Ansible run must report `changed=0`.

## 5. Change a rule

1. Edit `ansible/files/firewall/<node>.nft` (e.g. allow `443` on `tailscale0`
   for a new service).
2. Dry run, then apply (section 4). The file is validated with `nft -c` before
   it is installed; the service is reloaded (`nft -f`, atomic: the old table
   is replaced in one step).
3. Positive and negative test for the changed port.

## 6. Rollback

| Situation | Command (on the node) |
|---|---|
| Turn the firewall off now and at boot | `sudo systemctl disable --now lab-firewall` |
| Turn it off now only (back at next boot) | `sudo systemctl stop lab-firewall` |
| Back on | `sudo systemctl enable --now lab-firewall` |
| Locked out (no SSH) | local console: keyboard + screen (Pi), USB network (Jetson), then the first command |

## 7. Reading the log

`sudo journalctl -k | grep lab-drop` shows lines like:

```
lab-drop: IN=wlan0 … SRC=192.0.2.32 DST=192.0.2.33 … PROTO=TCP … DPT=22 … SYN
```

| Field | Meaning |
|---|---|
| `IN=` | interface it arrived on (`wlan0` = home Wi-Fi, `tailscale0` = VPN) |
| `SRC=` / `DST=` | sender / this node |
| `PROTO=` / `DPT=` | protocol / port it tried to reach |
| `SYN` | a new TCP connection attempt |

Seen on the Pi (2026-11-20): the SSH test from the laptop via Wi-Fi, and UDP
replies from the router to Tailscale's UPnP port-mapping requests. Blocking
those is fine: Tailscale connects directly without UPnP.
