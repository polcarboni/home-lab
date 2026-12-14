# Runbook: lab users page

The lab site's users page, `https://lab.polcarboni.dev/users/`
([ADR 0019](../adr/0019-lab-users-page.md), Accepted). It shows the Linux
accounts of each lab machine. The lab site also gets a home page at `/`, and
the live view moves to `/liveview/` (`/live-view/` since 2026-12-14; the old
address redirects).

**Status:** phases 0–5 applied (table below): real accounts, access by
Tailscale role, change requests from the page (applied by the owner with
`scripts/lab-requests.py`), resource limits per user and machine. Phases 0–3
merged into `main` 2026-12-05 (branch `feat/lab-users`), phases 4–5 on
2026-12-07 (branch `feat/card-commands`); the phase commits are kept in
`main`'s history. Phase 0
showed **fake** accounts (`services/live-view/dev/mock_users.json`, yellow
"Simulation" banner), with only the "NOW" column real.

Why fake: every VPN user can still open every lab page (ADR 0016 phase 1).
Real account data comes only after per-page access (ADR 0019 phases 1–3).

| Phase (ADR 0019) | Section | Deploy from commit | State |
|---|---|---|---|
| 0. Demo with fake accounts | 2–4 | `d909612` | Deployed 2026-12-04 |
| 1. Close 8090 | [6](#6-phase-1-close-8090-webpy-behind-caddy-only) | `bd18bf7` | Applied 2026-12-04 ([result](#66-result-2026-12-04)) |
| 2. Roles from Tailscale | [7](#7-phase-2-roles-from-tailscale) | `ce50b6a` | Applied 2026-12-04 ([result](#75-result-2026-12-04)) |
| 3. Real accounts | [8](#8-phase-3-real-accounts) | `5269bfa` | Applied 2026-12-04 ([result](#84-result-2026-12-04)) |
| 4. Change requests | [10](#10-phase-4-change-requests) | `ecff1cf` | Page 2026-12-05; helper first real use 2026-12-07 ([result](#102-result-2026-12-07)) |
| 5. Limits per user and machine | [11](#11-phase-5-limits-per-user-and-machine) | `54c1c4e` (`site.yml`) | Applied 2026-12-05, Pi and Jetson ([result](#111-result-2026-12-05)) |

> **Since 2026-12-14** the page files (`index.html`, `home.html`, `users.html`,
> the TypeScript) come from the website repo (`tools/lab/`), not from home-lab.
> Deploying an old home-lab commit (the reverts below) now changes only
> `web.py`, the services and the settings; a page change is reverted in the
> website repo (`git revert`, push, then `live-view.yml --tags viewer`).

**Why each phase from its own commit:** `live-view.yml` deploys `web.py`, the
socket and the service file together, so the branch tip would bring every
phase at once. Each phase is deployed from its commit
(`git switch --detach <commit>`), in order, with its tests in between.
**Reverting a phase = deploying the previous phase's commit** (plus the
console change, if any). While detached, read this runbook from `main`:
`git show main:docs/runbooks/lab-users.md | less`. Back afterwards:
`git switch main`.

| What | Where |
|---|---|
| Page and data endpoint | `web.py` (same process as the live view), `/users/`, `/users/accounts` |
| Page files on the Pi | `/opt/lab-live/web/home.html`, `users.html`, `users.js` |
| Demo data on the Pi | `/etc/lab-live/users-demo.json` (copy of `mock_users.json`) |
| Switch | `lab_live_users_demo` in `ansible/live-view.yml` (`true` = demo data, `false` = none) |
| Deploy | `ansible-playbook live-view.yml --tags viewer -K` |

Nothing in SSH, the firewall, Tailscale or Caddy changes. Caddy already sends
every path except `css/`, `js/`, `img/` to `web.py`.

## 1. Preview on the laptop (fake agents too)

```bash
cd ~/home-lab
services/live-view/dev/preview.sh
```

Open `http://127.0.0.1:8090/`. The preview passes `--users dev/mock_users.json`
to `web.py` and rebuilds `users.js` on every change of `src/users.ts` (website repo, `tools/lab/`).

## 2. Deploy (phase 0)

Rollback first: [section 4](#4-revert).

```bash
cd ~/home-lab
git switch --detach d909612   # phase 0 (was the branch tip then)
git status --short            # nothing staged or modified in services/ or ansible/
cd ansible
ansible-playbook live-view.yml --tags viewer --check --diff -K
```

Expected in the dry run (Pi only; the page is built on the laptop first):

| Task | Expected |
|---|---|
| `Viewer program` | `changed`: `web.py` (new routes) |
| `Web page (skeleton + built logic)` | `changed`: `index.html` (menu), `home.html`, `users.html`, `users.js` (new) |
| `Users page demo data` | `changed`: `/etc/lab-live/users-demo.json` (new) |
| `Web page service` | `changed`: `ExecStart=… web.py --users /etc/lab-live/users-demo.json` |
| `No users page demo data` | `skipping` |
| Everything else | `ok` |

Then apply:

```bash
ansible-playbook live-view.yml --tags viewer -K
```

The page restarts only if someone is watching it; otherwise the next visit
starts the new version.

## 3. Verify

### On the Pi (read-only)

```bash
ssh raspberrypi
systemctl cat lab-live-web.service | grep ExecStart
ls -l /opt/lab-live/web/ /etc/lab-live/users-demo.json
```

Expected: `ExecStart=… web.py --users /etc/lab-live/users-demo.json`; the web
folder holds `app.js`, `home.html`, `index.html`, `users.html`, `users.js`;
the demo file exists (`-rw-r--r-- root root`).

### From the laptop (Tailscale on)

```bash
L=https://lab.polcarboni.dev
for p in / /live-view/ /users/ /users/accounts /users/users.js /live-view/app.js /info /users/nothing; do
  printf '%-18s ' "$p"; curl -s -o /dev/null -w '%{http_code}\n' "$L$p"
done
curl -s -o /dev/null -w '%{http_code} -> %{redirect_url}\n' $L/live-view
curl -s -o /dev/null -w '%{http_code} -> %{redirect_url}\n' $L/liveview/
curl -s $L/users/accounts | python3 -c 'import sys, json; d = json.load(sys.stdin); print(d["source"], list(d["hosts"]))'
```

| Test | Expected | Kind |
|---|---|---|
| `/`, `/live-view/`, `/users/` | `200` | positive |
| `/users/accounts`, `/users/users.js`, `/live-view/app.js` | `200` | positive |
| `/info` (old address of the live view) | `200` | positive: old addresses still work |
| `/live-view` (no slash) | `302 -> …/live-view/` | positive |
| `/liveview/` (old address, before 2026-12-14) | `301 -> …/live-view/` | positive: bookmarks keep working |
| `/users/nothing` | `404` | negative: only known paths |
| Accounts | `simulation ['raspberrypi', 'nvidia-jetson-orin-nx']` | positive: **fake** data |

### In the browser

| Page | Expected |
|---|---|
| `/` | Two cards: Live view, Users |
| `/live-view/` | The live view as before; menu has "Users" |
| `/users/` | Yellow "Simulation" banner; one card per machine with a green LED; the fake accounts; "NOW" shows the **real** activity (your own SSH session as `polcarboni`) |
| Phone, Tailscale **off** | Not reachable (as for the whole lab site) |

## 4. Revert

Two ways. Neither touches SSH, the firewall or Tailscale.

### A. Back to `main` completely

```bash
cd ~/home-lab
git switch main
cd ansible
ansible-playbook live-view.yml --tags viewer --check --diff -K   # web.py, index.html, service file go back
ansible-playbook live-view.yml --tags viewer -K
ssh raspberrypi 'sudo rm -f /opt/lab-live/web/home.html /opt/lab-live/web/users.html /opt/lab-live/web/users.js /etc/lab-live/users-demo.json'
```

`main`'s playbook doesn't know the new files, so the last line removes them
(harmless if left: nothing uses them).

Check: `https://lab.polcarboni.dev/` shows the live view again;
`/users/` → `404`; `systemctl cat lab-live-web.service | grep ExecStart` has no
`--users`.

### B. Keep the new pages, drop the demo data (stay on the branch)

Set `lab_live_users_demo: false` in `ansible/live-view.yml`, then dry run and
apply as in section 2. The demo file and the `--users` option are removed;
`/users/` says "No accounts: no accounts source (web.py --users FILE)".

## 5. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `/users/` says "users.js not built yet" | Build step skipped or failed | Run `npm run build` in the website repo's `tools/lab`, deploy again |
| "No accounts: no accounts source" | `web.py` started without `--users` | Check `ExecStart`; `systemctl daemon-reload` happens in the playbook; the page process picks up the new `ExecStart` at its next start (it exits 60 s after the last viewer) |
| Cards stay grey ("waiting for the live stream") | `/users/events` not answering | `sudo journalctl -u lab-live-web -n 30` on the Pi |
| Home page shows unstyled | The website's look missing | See the [lab site runbook](lab-site.md) |

## 6. Phase 1: close 8090 (web.py behind Caddy only)

Until now `web.py` listened on `8090` on every interface, the Pi firewall let
`8090` in on `tailscale0`, and the Tailscale policy let members reach it. So
anyone on the VPN could skip Caddy, and with it the role check of phase 2.

| Piece | Before | After |
|---|---|---|
| `lab-live-web.socket` | `ListenStream=8090` | `ListenStream=127.0.0.1:8090` |
| Pi firewall (`raspberrypi.nft`) | Rule 9: `tailscale0 tcp dport 8090 accept` | Rule removed (443 becomes rule 9) |
| Tailscale policy | Members → `tag:gateway` `tcp:443`, `tcp:8090` | `tcp:443` only; the member test **denies** `tag:gateway:8090` |

Order: the socket first (closes the port by itself), then the firewall
(cleanup, and a second gate), then the policy (a third gate). Each step works
without the next one.

**Safety:** keep one SSH session to the Pi open until step 3 is verified from
a new session. The firewall file is checked with `nft -c` before it is
installed. SSH (22) and HTTPS (443) rules are not touched.

### 6.1 Before: what works today

From the laptop (owner, VPN on). Use the Pi's full MagicDNS name, because the
short name fails on the home network (ADR 0016):

```bash
PI=raspberrypi.tailXXXXXX.ts.net        # the real name: `tailscale status` on the laptop
curl -s -o /dev/null -w '%{http_code}\n' --max-time 5 http://$PI:8090/
curl -s -o /dev/null -w '%{http_code}\n' https://lab.polcarboni.dev/
```

Expected: `200` and `200`.

### 6.2 Step 1: the socket on localhost

```bash
cd ~/home-lab
git switch --detach bd18bf7        # phase 1
cd ansible
ansible-playbook live-view.yml --tags viewer --check --diff -K
```

Expected in the diff: only `lab-live-web.socket`,
`-ListenStream=8090` / `+ListenStream=127.0.0.1:8090` (plus its comment).
Then apply (same command without `--check --diff`). The handler restarts the
socket; an open page reconnects by itself.

Check on the Pi:

```bash
ss -Htln 'sport = :8090'
```

Expected: one line, `127.0.0.1:8090` (before: `*:8090`).

From the laptop:

| Test | Expected | Kind |
|---|---|---|
| `curl -s -o /dev/null -w '%{http_code}\n' --max-time 5 http://$PI:8090/` | `000` (connection refused) | negative |
| `curl -s -o /dev/null -w '%{http_code}\n' https://lab.polcarboni.dev/live-view/` | `200` | positive: Caddy still reaches it |
| Browser: `https://lab.polcarboni.dev/live-view/` | Live values every second | positive |

### 6.3 Step 2: the firewall rule

```bash
ansible-playbook firewall.yml --limit raspberrypi --check --diff -K
```

Expected in the diff: rule 9 (`tcp dport 8090`) removed, the lab site rule
renumbered to 9 with a longer comment. Nothing else. Then apply (without
`--check --diff`).

Check on the Pi, and SSH from a **new** session:

```bash
sudo nft list chain inet lab input | grep -c 'dport 8090'      # 0
sudo nft list chain inet lab input | grep -E 'dport (22|443)'  # both still there
```

| Test | Expected | Kind |
|---|---|---|
| New SSH session to the Pi | Logs in | positive |
| `https://lab.polcarboni.dev/` | `200` | positive |
| `curl … http://$PI:8090/` | `000` (now the firewall drops it: wait for the 5 s timeout) | negative |

### 6.4 Step 3: the Tailscale policy

In the Tailscale admin console → Access controls, two edits (the redacted
version is in [`tailscale/policy.hujson`](../../tailscale/policy.hujson)):

1. The members' web grant: `"ip": ["tcp:443", "tcp:8090"]` → `"ip": ["tcp:443"]`.
2. The member test: move `"tag:gateway:8090"` from `accept` to `deny`.

Save: Tailscale runs the tests and refuses the save if one fails. Copy the
saved policy into `tailscale/policy.private.hujson` (gitignored).

| Test | Expected | Kind |
|---|---|---|
| Policy save | Accepted (all tests pass) | positive |
| Member device (or phone with a member login): `https://lab.polcarboni.dev/` | Home page | positive |
| Member device: `http://raspberrypi:8090` | Not reachable | negative |

### 6.5 Revert phase 1

Reverse order. Keep an SSH session to the Pi open.

1. Policy: put `"tcp:8090"` back into the members' web grant, and
   `"tag:gateway:8090"` back into the member test's `accept`. Save.
2. Firewall and socket from phase 0's commit:

   ```bash
   cd ~/home-lab
   git switch --detach d909612        # phase 0
   cd ansible
   ansible-playbook firewall.yml --limit raspberrypi --check --diff -K    # rule 9 (8090) back
   ansible-playbook firewall.yml --limit raspberrypi -K
   ansible-playbook live-view.yml --tags viewer --check --diff -K         # ListenStream=8090 back
   ansible-playbook live-view.yml --tags viewer -K
   ```

3. Check: `ss -Htln 'sport = :8090'` on the Pi shows `*:8090`, and
   `curl … http://$PI:8090/` from the laptop gives `200`.

Phase 2 must be reverted before phase 1: without phase 1 the role check can
be skipped.

### 6.6 Result (2026-12-04)

Applied from `bd18bf7`, laptop as the owner, one SSH session to the Pi kept
open throughout.

**Before** (laptop):

```
$ curl -s -o /dev/null -w '%{http_code}\n' --max-time 5 http://$PI:8090/
200
```

```
$ ss -Htln 'sport = :8090'          # Pi
LISTEN  0  128  *:8090  *:*
```

**Step 1, socket.** The dry run showed `changed=2` (the socket file and its
restart handler); applied. Then:

```
$ ss -Htln 'sport = :8090'          # Pi
LISTEN  0  128  127.0.0.1:8090  0.0.0.0:*

$ curl … http://$PI:8090/           # laptop
000
$ curl … https://lab.polcarboni.dev/liveview/
200
```

**Step 2, firewall.** Dry run diff, only the 8090 rule and the comments:

```
-        # 9. lab-live web page (ADR 0009). Only through the VPN; the
-        #    Tailscale policy lets only the admin reach it (members: 22, 443 only).
-        iifname "tailscale0" tcp dport 8090 accept comment "lab-live web"
-
-        # 10. Lab site, HTTPS (ADR 0016). Only through the VPN; Caddy also
-        #     listens only on the Tailscale IP. Members may reach 443 (Tailscale policy).
+        # 9. Lab site, HTTPS (ADR 0016). Only through the VPN; Caddy also
+        #    listens only on the Tailscale IP. Members may reach 443 (Tailscale policy).
+        #    The live view and users pages (web.py, 8090) listen on 127.0.0.1
+        #    only, behind Caddy: no rule for 8090 (removed for ADR 0019).
         iifname "tailscale0" tcp dport 443 accept comment "lab site"
```

Recap `ok=7 changed=2 failed=0 skipped=4` (the skipped tasks are the
iptables variant, for the Jetson). Applied; then, from a new SSH session:

```
$ sudo nft list chain inet lab input | grep -c 'dport 8090'
0
$ sudo nft list chain inet lab input | grep -E 'dport (22|443)'
        iifname "tailscale0" tcp dport 22 accept
        iifname "tailscale0" tcp dport 443 accept comment "lab site"

$ curl … http://$PI:8090/           # laptop: now dropped by the firewall (5 s timeout)
000
$ curl … https://lab.polcarboni.dev/liveview/
200
```

**Step 3, policy.** Members' web grant `tcp:443` only; the member test denies
`tag:gateway:8090`. Saved in the console, all tests passed.

| Lock | Before | After |
|---|---|---|
| Socket | `*:8090` | `127.0.0.1:8090` |
| Firewall | `tailscale0 tcp dport 8090 accept` | no rule |
| Policy (members) | `tcp:443`, `tcp:8090` | `tcp:443`; tested deny on `tag:gateway:8090` |
| Laptop → Pi `:8090` | `200` | `000` |
| Laptop → `lab.polcarboni.dev/liveview/` | `200` | `200` |

## 7. Phase 2: roles from Tailscale

Who may open `/users/` comes from the Tailscale policy: an app capability
`polcarboni.dev/cap/lab` with `{"users": "admin"}` (`group:admins`) or
`{"users": "view"}` (`autogroup:member`). Checked twice:

| Where | How |
|---|---|
| Caddy | `forward_auth` asks `web.py /auth` before any `/users` request; anything but `2xx` goes back to the browser |
| `web.py` | Every `/users…` request: `tailscale whois --json <visitor>` → role. No role, no answer, no address → `403`. Answers cached 30 s |

The visitor's address is the last `X-Forwarded-For` entry, which Caddy sets
itself; `web.py` trusts that header only on connections from localhost
(phase 1 makes that the only way in). `view` gets no keys, homes, login
addresses, leftover homes or service accounts: `web.py` leaves them out of
the data.

Still the **fake** accounts in this phase (`lab_live_users_demo: true`).

### 7.1 Pre-check: whois works inside the page's sandbox

`web.py` runs with `DynamicUser=yes` and a read-only system. Check that
`tailscale whois` works under the same settings, on the Pi:

```bash
ME=$(tailscale status --json | python3 -c 'import sys,json; print(json.load(sys.stdin)["Self"]["TailscaleIPs"][0])')
sudo systemd-run --pipe --wait --quiet -p DynamicUser=yes -p ProtectSystem=strict -p ProtectHome=yes \
  -p PrivateDevices=yes -p RestrictAddressFamilies="AF_INET AF_INET6 AF_UNIX" \
  tailscale whois --json "$ME" | python3 -c 'import sys,json; d=json.load(sys.stdin); print(d["Node"]["Name"])'
```

Expected: the Pi's own MagicDNS name (`raspberrypi.tailXXXXXX.ts.net.`).
An error here means `web.py` would refuse everyone: stop and check before
going on.

### 7.2 Step 1: the grants in the policy

Tailscale admin console → Access controls: add the two `app` grants from
[`tailscale/policy.hujson`](../../tailscale/policy.hujson) ("Lab site roles").
Save; copy into `tailscale/policy.private.hujson`.

Check on the Pi, with the laptop's Tailscale address (`tailscale ip -4` on
the laptop) and, if available, a member device's:

```bash
tailscale whois --json <address> | python3 -c 'import sys,json; d=json.load(sys.stdin); print(d["UserProfile"]["LoginName"], d.get("CapMap", {}).get("polcarboni.dev/cap/lab"))'
```

| Address | Expected |
|---|---|
| Laptop (owner) | `<your login> [{'users': 'admin'}, {'users': 'view'}]`: the owner is also a member, so both grants apply; `web.py` takes `admin` |
| Member device | `<member login> [{'users': 'view'}]` |

### 7.3 Step 2: `web.py` and Caddy

```bash
cd ~/home-lab
git switch --detach ce50b6a        # phase 2
cd ansible
ansible-playbook live-view.yml --tags viewer --check --diff -K   # web.py, users.js changed
ansible-playbook live-view.yml --tags viewer -K
ansible-playbook lab-site.yml --tags caddy --check --diff -K     # Caddyfile: the @users block
ansible-playbook lab-site.yml --tags caddy -K
```

`lab-site.yml` checks the new Caddyfile with `caddy adapt` before installing
it, then restarts Caddy (about a second).

### 7.4 Tests

From the laptop (owner):

```bash
L=https://lab.polcarboni.dev
curl -s $L/users/accounts | python3 -c 'import sys,json; d=json.load(sys.stdin); a=d["hosts"]["raspberrypi"]["accounts"][0]; print(d["role"], "keys" in a)'
curl -s -o /dev/null -w '%{http_code}\n' -H 'X-Forwarded-For: 100.64.0.99' $L/users/accounts
```

On the Pi (a tagged device: no role in the policy):

```bash
TS=$(tailscale ip -4)
for p in /users/ /users/accounts /live-view/ /; do
  printf '%-16s ' "$p"; curl -s -o /dev/null -w '%{http_code}\n' --resolve lab.polcarboni.dev:443:$TS https://lab.polcarboni.dev$p
done
sudo journalctl -u lab-live-web -n 20 --no-pager | grep refused
```

| Test | Expected | Kind |
|---|---|---|
| Laptop: accounts | `admin True` | positive: admin sees keys |
| Laptop with a forged `X-Forwarded-For` | `200` (Caddy replaces the header: still the owner) | negative: no spoofing |
| Pi: `/users/`, `/users/accounts` | `403` | negative: no role |
| Pi: `/live-view/`, `/` | `200` | positive: other pages unchanged |
| Journal | `refused /auth for raspberrypi.tailXXXXXX.ts.net` (a tagged device: Tailscale gives the device name, not a person), once per request; only `/auth`, because Caddy stops the request there | — |
| Member device: `/users/` | Page with "you: view only"; no KEYS / HOME columns; last login without address | positive (reduced view) |

### 7.5 Result (2026-12-04)

**Pre-check** (Pi), `whois` under the page's sandbox settings:

```
raspberrypi.tailXXXXXX.ts.net.
```

**Policy**: the two `app` grants saved, tests passed. `whois` on the laptop's
address, from the Pi:

```
polcarboni@github [{'users': 'admin'}, {'users': 'view'}]
```

**Dry runs** (from `ce50b6a`): `live-view.yml` `changed=2` (`web.py`,
`users.js`; service, socket, demo data `ok`); `lab-site.yml` `changed=2`
(the Caddyfile: the `@users` block with `forward_auth … uri /auth`, and
comments). **Applied:** `changed=3` (plus the page restart, a page was open)
and `changed=2`; the Caddyfile passed `caddy adapt` on the Pi.

**Tests:**

```
$ curl -s $L/users/accounts | python3 -c '… print(d["role"], "keys" in a)'      # laptop
admin True
$ curl -s -o /dev/null -w '%{http_code}\n' -H 'X-Forwarded-For: 100.64.0.99' $L/users/accounts
200

$ for p in /users/ /users/accounts /liveview/ /; do … --resolve …; done          # Pi, no role
/users/          403
/users/accounts  403
/liveview/       200
/                200
$ sudo journalctl -u lab-live-web -n 20 --no-pager | grep refused
… lab-live web: refused /auth for raspberrypi.tailXXXXXX.ts.net
… lab-live web: refused /auth for raspberrypi.tailXXXXXX.ts.net
```

Browser (owner): status line "you: admin", KEYS and HOME columns shown.

| Test | Result |
|---|---|
| Owner gets `admin` and the full data | ✅ `admin True` |
| Forged `X-Forwarded-For` | ✅ ignored (Caddy replaces it; still the owner) |
| Device without a role | ✅ `403` on the page and the data; refused by Caddy already |
| Other pages | ✅ `200` |
| Member device ("view only") | Not tested yet |

### 7.6 Revert phase 2

```bash
cd ~/home-lab
git switch --detach bd18bf7        # phase 1
cd ansible
ansible-playbook live-view.yml --tags viewer --check --diff -K   # web.py without the role check
ansible-playbook live-view.yml --tags viewer -K
ansible-playbook lab-site.yml --tags caddy --check --diff -K     # Caddyfile without @users
ansible-playbook lab-site.yml --tags caddy -K
```

Then remove the two `app` grants in the console (harmless if left: nothing
reads them). In between, `/users/` answers `404` (Caddy still asks `/auth`,
which the old `web.py` doesn't have): closed, never open.

## 8. Phase 3: real accounts

`users-snapshot.yml` reads the accounts on every lab machine (read-only, as
root) and writes `/etc/lab-live/accounts.json` on the Pi (`root:lab-live`,
`0640`). `web.py` reads it (`SupplementaryGroups=lab-live`); the demo file is
removed. **Only after phases 1 and 2 are verified.**

| Read on each machine | From |
|---|---|
| Accounts (UID 1000–59999 with a login shell), lab groups | `/etc/passwd`, `/etc/group` |
| Locked (`usermod -L -e 1`), expiry | `/etc/shadow` |
| Last login, from where | `/var/log/lastlog` (or `lastlog2` where the system has it) |
| SSH keys | `ssh-keygen -l` on `~/.ssh/authorized_keys`: type, truncated fingerprint, comment |
| Home | mode, size (`du`, max 60 s per home; `?` if longer) |
| Limits in force | `systemctl show user-<UID>.slice` (CPU quota, memory) |
| Leftover homes | Folders in `/home` without an account |
| Service accounts | Accounts without login (UID ≥ 1000), plus `lab-live`, `caddy`, … |

### 8.1 Step 1: the snapshot

```bash
cd ~/home-lab
git switch --detach 5269bfa        # phase 3 (with the fixes and the home page)
cd ansible
ansible-playbook users-snapshot.yml --check --diff -K
```

Expected: `Account snapshot` `ok` on both machines (it runs in the dry run
too: it only reads), and a diff for `/etc/lab-live/accounts.json` (new file)
with **your real accounts**. Look at it on screen: never paste it anywhere.
Then without `--check --diff`. Check on the Pi:

```bash
sudo ls -l /etc/lab-live/accounts.json          # -rw-r----- root lab-live
sudo python3 -m json.tool /etc/lab-live/accounts.json | grep -c '"name"'
```

### 8.2 Step 2: the page reads it

```bash
ansible-playbook live-view.yml --tags viewer --check --diff -K
ansible-playbook live-view.yml --tags viewer -K
```

Expected in the diff: `ExecStart=… --users /etc/lab-live/accounts.json`,
`SupplementaryGroups=lab-live`, `users.js`; the demo file removed. If the play
stops with "No /etc/lab-live/accounts.json yet", step 1 wasn't applied.

**Close the lab tabs first, then stop the running page on the Pi:**

```bash
sudo systemctl stop lab-live-web.service     # the socket starts it again, with the new settings
systemctl show lab-live-web.service -p ExecStart -p SupplementaryGroups | cut -c1-120
```

A page that was already running keeps its old settings (the demo file, which
this step deletes) until it exits. Before `6191f62` the stop took up to **90 s**
while a viewer was connected (bug, see [8.4](#84-result-2026-12-04)); a
deploy that replaces older code still waits that once. Requests wait
meanwhile; use `curl -m 10` so a test doesn't hang.

### 8.3 Tests

| Test | Expected | Kind |
|---|---|---|
| Owner, `/users/` | No yellow banner; your real accounts on both machines; drift column against `users.yml`; LIMITS shows the guest limits (0.5 cores · 2.0 GB) | positive |
| Owner: the guest's status | "until <date>" or "⚠ expires in N d" | positive |
| Jetson card | The locked account `user` as "🔒 locked", "? not in list" | positive (known finding) |
| Member device, `/users/` | Real names, roles, status, limits; no keys, homes, login addresses | positive (reduced view) |
| Pi: `curl --resolve … /users/accounts` | `403` | negative |
| Pi: `sudo -u nobody cat /etc/lab-live/accounts.json` | `Permission denied` | negative: file readable only by root and `lab-live` |

Refresh the data whenever accounts change: run `users-snapshot.yml` again.
The page shows when the data was read. Your own last login is always "just
now" after a snapshot: Ansible logs in over SSH to read the machines.

### 8.4 Result (2026-12-04)

**First snapshot dry run** (from `6031681`): both collectors ran, Jetson
`changed=0`, the Pi `changed=1` (the new file). Accounts, groups, keys,
homes, limits and service accounts right, but **no last login for anyone**.
Cause: `/var/log/lastlog` has 296-byte records on 64-bit ARM (8-byte time),
the collector read 292 (x86). Checked on both machines: the file is
1 510 192 bytes = 5102 × 296 (UID 0…5101). Fixed in `e106450`; the second
dry run showed the last logins.

**Applied** (from `e106450`):

```
$ sudo ls -l /etc/lab-live/accounts.json                 # Pi
-rw-r----- 1 root lab-live 9121 Dec  4 23:09 /etc/lab-live/accounts.json
$ sudo -u nobody cat /etc/lab-live/accounts.json
cat: /etc/lab-live/accounts.json: Permission denied
```

`live-view.yml` dry run `changed=3`: `users.js` (LIMITS column), the demo
file removed, the service file (`--users /etc/lab-live/accounts.json`,
`SupplementaryGroups=lab-live`). Applied, then `systemctl stop` on the Pi
with two tabs open:

```
23:10:44 systemd: Stopping lab-live-web.service …
23:12:14 systemd: State 'stop-sigterm' timed out. Killing.
23:12:14 systemd: Started lab-live-web.service …
23:12:14 lab-live web: started on systemd socket ('127.0.0.1', 8090), 2 servers, …
```

**Tests:**

```
$ curl -s -m 10 $L/users/accounts | python3 -c '… print(d["source"], d["role"], sorted(d["hosts"]))'
snapshot admin ['nvidia-jetson-orin-nx', 'raspberrypi']
$ curl -s -m 10 -o /dev/null -w '%{http_code}\n' --resolve … /users/accounts      # Pi, no role
403
```

| Test | Result |
|---|---|
| Owner gets the real data | ✅ `snapshot admin`, both machines |
| Device without a role | ✅ `403` |
| File readable only by root and `lab-live` | ✅ `Permission denied` for `nobody` |
| Member device (reduced view) | Not tested yet |

**Findings in the real data:**

| Finding | Action |
|---|---|
| Guest `labtest` expired on 2026-11-26, still on both machines (2 keys) | Decide: `state: absent` or a new date in `users.yml` |
| Jetson: account `user` (UID 1001), locked, not in `users.yml`, home `0750` | Known (ADR 0019 follow-ups) |

**Bug found and fixed:** `web.py` ignored SIGTERM while viewers were
connected: an open `/events` stream never ends, and `events()` swallowed the
cancellation. `systemctl stop` took 55–90 s (aiohttp 3.11 on the Pi gives up
after 60 s, else systemd kills at 90 s). The same code serves the live view,
so `main` has it too. Fixed in `6191f62` (open streams closed in
`on_shutdown`); tested locally (exit in 1 s instead of never) and on the Pi:
with the live view open, `time sudo systemctl stop lab-live-web.service` is
immediate (before: `real 0m55.517s`).

**Checked and dropped:** the page showed 2 processes for the locked `user`
on the Jetson once. Afterwards: no processes, no crontab, no log entries for
UID 1001 today: a one-off.

### 8.5 Home page: who you are (2026-12-04)

`/me` (`1f42f50`) returns the visitor's own role, login, display name and
device, from the same `tailscale whois` as the role check. It is open to every
visitor: it only describes the visitor. The home page shows it
between the text and the cards (role badge, what the role can see; the Users
card dimmed without a role). Deployed with `live-view.yml --tags viewer` (`web.py`, `home.html`); no Caddy
change. (The page commit left this history with the page code, 2026-12-14.)

```
$ curl -s -m 10 https://lab.polcarboni.dev/me | python3 -c '… print(d["role"], bool(d["login"]), d["device"])'
admin True hp-probook-450-g7                                   # laptop (owner)
$ curl -s -m 10 --resolve lab.polcarboni.dev:443:$TS https://lab.polcarboni.dev/me      # Pi, no role
{"role": null, "login": "raspberrypi.tailXXXXXX.ts.net", "name": "raspberrypi", "device": "raspberrypi"}
```

A tagged device has no person: Tailscale gives its full device name as the
login. Revert: deploy `6191f62` the same way.

**Icons and the Admin view line** (`5269bfa`, deployed 2026-12-04): the card
shows name, login and device on their own lines with filled icons (person;
the website's `mail.svg`; computer, or phone for iOS/Android from the OS
Tailscale reports, `/me` field `kind`). `/users/` shows an "Admin view" badge
under the title for admins only; the status line has no role text.

```
$ curl -s -m 10 https://lab.polcarboni.dev/me | python3 -c '… print(d["role"], d["kind"])'
admin computer                                                 # laptop
```

Phone: the phone icon. Revert: in the website repo (page files, since 2026-12-14).

### 8.6 Revert phase 3

```bash
cd ~/home-lab
git switch --detach ce50b6a        # phase 2: demo data again
cd ansible
ansible-playbook live-view.yml --tags viewer --check --diff -K
ansible-playbook live-view.yml --tags viewer -K
ssh raspberrypi 'sudo rm -f /etc/lab-live/accounts.json'      # real data: don't leave it behind
```

## 9. Full revert (all phases, back to `main`)

In this order; keep an SSH session to the Pi open.

1. Phase 3: `ssh raspberrypi 'sudo rm -f /etc/lab-live/accounts.json'`.
2. Code from `main`:

   ```bash
   cd ~/home-lab && git switch main && cd ansible
   ansible-playbook live-view.yml --tags viewer --check --diff -K && ansible-playbook live-view.yml --tags viewer -K
   ansible-playbook lab-site.yml --tags caddy --check --diff -K && ansible-playbook lab-site.yml --tags caddy -K
   ansible-playbook firewall.yml --limit raspberrypi --check --diff -K && ansible-playbook firewall.yml --limit raspberrypi -K
   ssh raspberrypi 'sudo rm -f /opt/lab-live/web/home.html /opt/lab-live/web/users.html /opt/lab-live/web/users.js /etc/lab-live/users-demo.json'
   ```

3. Console: the policy from `main`'s `tailscale/policy.hujson` (members
   `tcp:443`, `tcp:8090`; no `app` grants), with the real logins.
4. Check: `https://lab.polcarboni.dev/` shows the live view; `/users/` → `404`;
   `http://$PI:8090/` → `200` from the laptop; new SSH session works.

## Resource limits: check on the Jetson

Per-user limits (ADR 0019) use the same mechanism as today's guest limits: a
systemd drop-in per user slice. These checks were run on 2026-12-04 over SSH,
as the admin user, with **temporary** limits that end with each test
(`systemd-run --scope`); nothing was written to disk.

### Read-only: is it there?

```bash
stat -fc %T /sys/fs/cgroup
cat /sys/fs/cgroup/cgroup.controllers
cat /proc/self/cgroup
systemctl show user-1000.slice -p MemoryMax -p MemorySwapMax -p CPUQuotaPerSecUSec -p TasksMax
ls /etc/systemd/system/ | grep 'user-.*slice'
swapon --show
cat /sys/fs/cgroup/user.slice/user-1000.slice/user@1000.service/cgroup.controllers
```

```
cgroup2fs
cpuset cpu io memory hugetlb pids
0::/user.slice/user-1000.slice/session-3.scope
CPUQuotaPerSecUSec=infinity
MemoryMax=infinity
MemorySwapMax=infinity
TasksMax=40561
user-5101.slice.d                  # a guest's limits, written by Ansible
NAME       TYPE        SIZE USED PRIO
/dev/zram0 partition 977.7M   0B    5
…                                  # 8 zram devices, 7.6 GiB swap in total
memory pids                        # delegated to the user's own systemd
```

The guest slice: `CPUQuotaPerSecUSec=500ms` (= 50 %), `MemoryMax=2147483648` (2 GiB).

### CPU: 4 busy processes, 50 % together

```bash
systemd-run --user --scope -p CPUQuota=50% -- timeout 20 sh -c 'for i in 1 2 3 4; do yes > /dev/null & done; wait'
```

`top` in a second session: the four `yes` at 12.7 + 12.7 + 11.8 + 10.8 % =
**48 %**, machine 92 % idle. The limit covers **all** of a user's processes
together. `CPUQuota` counts per core: 100 % = one of the Jetson's 8 cores.

If the CPU limit doesn't apply with `--user` (the user manager isn't given the
`cpu` controller, see `memory pids` above), run it through the system manager:
`sudo systemd-run --scope --uid=polcarboni -p CPUQuota=50% -- …`.

### Memory: 300 MB limit

```bash
systemd-run --user --scope -p MemoryMax=300M -p MemorySwapMax=0 -- python3 -c "
a = []
for i in range(20):
    a.append(bytearray(50 * 1024 * 1024))
    print(len(a) * 50, 'MB', flush=True)
"
```

```
50 MB
…
250 MB
Killed
```

### GPU memory under a 1.5 GB limit

```bash
systemd-run --user --scope -p MemoryMax=1500M -p MemorySwapMax=0 -- ~/.venv/yolo/bin/python -c "
import torch
x = []
for i in range(12):
    x.append(torch.empty(256 * 1024 * 1024, dtype=torch.uint8, device='cuda'))
    torch.cuda.synchronize()
    print((i + 1) * 256, 'MB on GPU', flush=True)
"
```

```
256 MB on GPU
512 MB on GPU
768 MB on GPU
1024 MB on GPU
Killed
```

### Who killed them

```bash
sudo dmesg | grep -i "memory cgroup out of memory" | tail -3
```

```
Memory cgroup out of memory: Killed process … (python3) total-vm:326484kB, anon-rss:306220kB, … UID:1000 …
Memory cgroup out of memory: Killed process … (python) total-vm:18745320kB, anon-rss:1643944kB, … UID:1000 …
```

Both kills came from the memory limit. The GPU buffers appear as normal
process memory (`anon-rss` ≈ 1.57 GB), because the Jetson's GPU uses the same
RAM: **`MemoryMax` caps RAM and GPU memory together.** PyTorch with CUDA
takes about 0.5 GB before any model.

| Finding | Consequence |
|---|---|
| CPU, memory, processes can be capped per user | Defaults per role, overrides per user and machine (ADR 0019) |
| GPU memory counts toward `MemoryMax` | No separate GPU limit needed; GPU users need ≥ 2 GB |
| zram swap (7.6 GiB) | Always set `MemorySwapMax`, or the memory limit is soft |
| GPU compute can't be split per user | GPU access stays yes/no (`gpu` capability) |
| The locked account `user` is still in `video` and `render` | Cleanup follow-up |

## 10. Phase 4: change requests

Admins ask for changes on the page; only the owner applies them, on the
laptop, through `users.yml` and Ansible. The page never changes an account
(ADR 0019).

| # | Where | Who | What |
|---|---|---|---|
| 1 | Page, **People** card | Admin | **Edit** (or **+ Add person**): role, end date, limits per machine (new person: name + SSH key). **Send request**: one request per person |
| 2 | Pi, `web.py --requests` | — | Checks the request (names, roles, dates, key, limit bounds) and keeps it in `/var/lib/lab-live-web/requests.json` (`0700`). The row shows "⏳ pending" |
| 3 | Laptop, `scripts/lab-requests.py` | Owner | Checks again, asks y / n / s, writes `users.yml` (+ `keys/NAME.pub`), removes handled requests from the Pi |
| 4 | Laptop, Ansible | Owner | `site.yml` dry run, apply, then `users-snapshot.yml` |

**Who can send:** admins only (role from the Tailscale policy, phase 2).
Members and guests don't see the card; `web.py` answers their requests with
`403` and also checks the `Origin` header, so another site can't send one
through an admin's browser.

**Role moves:** only member → admin is allowed (admin has no UID range, so
the UID stays). Every other move is refused on the page and by the helper:
members and guests have their own UID ranges, and a new UID would change who
owns the person's files. Guest → admin is refused too, because the playbook
never removes an end date.

Switch: `lab_live_requests` in `ansible/live-view.yml` (`false` = no People
card, `web.py` without `--requests`).

### 10.1 Apply a request

```bash
cd ~/home-lab
scripts/lab-requests.py --list        # read-only
scripts/lab-requests.py               # y = apply, n = refuse, s = keep pending
cd ansible
ansible-playbook site.yml --check --diff -K
ansible-playbook site.yml -K
ansible-playbook users-snapshot.yml -K   # the page shows the new state
```

The helper asks for the Pi's sudo password (passed to `sudo` only, never
stored). The old file stays as `users.yml.bak` (gitignored). Nothing on the
machines changes until `site.yml` runs.

### 10.2 Result (2026-12-07)

A request whose end date has already passed is refused (negative test):

```
1/1. labtest (guest)   [id 983767c7, asked by owner@example, 2026-12-05 15:22:28]
     end date: 2026-11-26 → 2026-12-06
   !! cannot be applied: end date '2026-12-06' is not a date from today on
   Refuse it (n) or keep it pending (s)? [n/s] n

Removed 1 handled request(s) from the Pi's list.

Applied 0, refused 1, still pending 0.
```

A new request from the page, applied (positive test). Only one line of
`users.yml` changes:

```
1/1. labtest (guest)   [id 89fccc84, asked by owner@example, 2026-12-07 11:37:47]
     end date: 2026-11-26 → 2026-12-09
   Apply to users.yml? [y/n/s] y

users.yml changed (old version: users.yml.bak):
@@ -4,4 +4,4 @@ lab_users:
     - name: labtest
       role: guest
       uid: 5101
-      expires_on: "2026-11-26"
+      expires_on: "2026-12-09"
Removed 1 handled request(s) from the Pi's list.

Applied 1, refused 0, still pending 0.
```

After `site.yml`, on the Pi and the Jetson (`sudo chage -l labtest`), same on both:

```
Password expires                    : never
Account expires                        : Dec 09, 2026
```

After `users-snapshot.yml`, the page shows `labtest` as an active guest
with end date 2026-12-09; the "1 guest expired" note is gone.

### 10.3 Revert phase 4

1. `lab_live_requests: false` in `ansible/live-view.yml`, then
   `ansible-playbook live-view.yml --tags viewer --check --diff -K` and apply.
2. Pending requests: `ssh raspberrypi 'sudo rm -rf /var/lib/private/lab-live-web'`.
3. A change already applied: `cp users.yml.bak users.yml`, run `site.yml` again.

## 11. Phase 5: limits per user and machine

Each role can have default limits (`lab_roles.<role>.limits` in
`ansible/group_vars/all/main.yml`; today only guests: `cpu_quota: "50%"`,
`memory_max: "2G"`). A person can have an override per machine in
`users.yml`:

```yaml
- name: anna
  role: member
  uid: 5001
  limits:
    nvidia-jetson-orin-nx: { cpu_quota: "400%", memory_max: "10G" }   # 400% = 4 cores; RAM + GPU memory
```

`site.yml` writes one systemd drop-in per user:
`/etc/systemd/system/user-<UID>.slice.d/50-lab-limits.conf`, with
`CPUQuota`, `MemoryMax` and `MemorySwapMax=0` (otherwise zram swap makes the
memory limit soft, see the Jetson checks above). No limits for a person on a
machine = no file; an old one is removed.

**Bounds check**, before anything is written: `cpu_quota` from 50 % to
cores × 100 %, `memory_max` from 512 MB to the machine's RAM minus 1 GB.
Outside them, `site.yml` stops and prints the allowed range. The page uses
the same bounds when an admin edits limits (phase 4).

### 11.1 Result (2026-12-05)

Applied with `site.yml` on the Pi and the Jetson. The guest `labtest`
(UID 5101), with the role default, on both machines:

```bash
systemctl show user-5101.slice -p CPUQuotaPerSecUSec -p MemoryMax -p MemorySwapMax
```

```
CPUQuotaPerSecUSec=500ms      # 50 % of one core
MemoryMax=2147483648          # 2 GiB
MemorySwapMax=0
```

First line of the drop-in: `# Managed by Ansible (home-lab, ADR 0019): role guest default`.

### 11.2 Revert phase 5

Not tested. Deploy the `site.yml` from before phase 5:

```bash
cd ~/home-lab && git switch --detach 54c1c4e~1 && cd ansible
ansible-playbook site.yml --check --diff -K     # only the limits drop-ins change
ansible-playbook site.yml -K
cd .. && git switch main
```

Only guests keep a limit (the old behaviour), without `MemorySwapMax`. Check
with `systemctl show` as above.
