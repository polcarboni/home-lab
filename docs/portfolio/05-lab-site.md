# A VPN-only HTTPS site for the lab: lab.polcarboni.dev

**Goal:** open the lab's web pages (first: the live view) at
`https://lab.polcarboni.dev` with a certificate every browser trusts, **only
over the VPN**, in the same look as the public website
([ADR 0016](../adr/0016-vpn-only-lab-site.md), runbook
[lab-site.md](../runbooks/lab-site.md)).

**Sides:** 💻 laptop (Ansible control node) → 🍓 Pi (Debian 13), over
Tailscale; ☁️ Cloudflare dashboard (DNS of `polcarboni.dev`).

> **Redaction note:** Tailscale IPs are replaced with `100.64.0.x`, the
> tailnet name with `tailXXXXXX`; tokens are never shown. Everything else is
> real output.

## 0. Starting point: why a name at all

`http://raspberrypi:8090` timed out from the laptop at home, while the Pi was
up. Ping worked; TCP did not:

```console
$ ping -c 2 raspberrypi
64 bytes from raspberrypi.home (2001:db8:abcd:1::10): icmp_seq=1 ttl=64 time=8.38 ms
$ grep ^search /etc/resolv.conf
search home tailXXXXXX.ts.net
$ curl -sS -m 8 -o /dev/null -w "%{http_code}\n" http://100.64.0.2:8090/
200
```

The router's search domain `home` comes first, so `raspberrypi` became
`raspberrypi.home`, the Pi's **home** address. The Pi's firewall accepts the
page only on `tailscale0`, so it dropped the request (correctly). The full
Tailscale name or IP worked. Instead of teaching every device the right
name, the lab gets its own: `lab.polcarboni.dev`, pointing at the Pi's
Tailscale IP, with HTTPS (`.dev` is HTTPS-only in every browser).

**How the certificate works without opening a port:** Caddy on the Pi asks
Let's Encrypt for a certificate and proves it controls the name with a
temporary DNS record (`_acme-challenge.lab…`), created through the Cloudflare
API (DNS-01). Nothing on the Pi is reachable from the internet.

## 1. Cloudflare token: only what Caddy needs

☁️ Dashboard → `https://dash.cloudflare.com/profile/api-tokens` → **Create
Token**. The 2026 form has four parts:

| Field | Value | Why |
|---|---|---|
| Token name | `caddy-lab-dns` | Label |
| Policies | Include · **Specific zone** · `polcarboni.dev`; DNS & Zones **2/12**: **DNS Edit**, **Zone Read**; every other group 0 | DNS Edit: create/delete the temporary record. Zone Read: the plugin looks up the zone's ID |
| Expiration | Empty | Renewal every ~60 days needs the token; an expired one would break it quietly |
| IP address filtering | Empty | The home connection's public address can change |

The template "Edit zone DNS" only ticks DNS Edit; my first instructions
missed **Zone Read**, which the Cloudflare plugin needs too (fixed in the
runbook). Least privilege: the token lives in a file on the Pi; if it leaked,
it could change DNS records of this one domain, nothing else in the account.

## 2. Token on the Pi, root only

🍓 The file is created empty and root-only **before** the secret goes in; the
token is typed in an editor, so it never lands in the shell history:

```console
$ sudo install -d -m 0755 /etc/caddy
$ sudo install -m 0600 -o root -g root /dev/null /etc/caddy/cloudflare.env
$ sudo nano /etc/caddy/cloudflare.env          # CLOUDFLARE_API_TOKEN=…
$ sudo ls -l /etc/caddy/cloudflare.env
-rw------- 1 root root 75 Dec  2 22:54 /etc/caddy/cloudflare.env
$ cat /etc/caddy/cloudflare.env
cat: /etc/caddy/cloudflare.env: Permission denied
```

systemd reads it (as root) when it starts Caddy; Caddy itself runs as its own
user and gets only the variable.

## 3. DNS record: the name points into the tailnet

☁️ `polcarboni.dev` → DNS → Records → Add record: type `A`, name `lab`, the
Pi's Tailscale IP (`tailscale ip -4` on the Pi), **DNS only** (grey cloud).
Proxied (orange) would send visitors to Cloudflare, which can't reach a
Tailscale address.

💻

```console
$ dig +short lab.polcarboni.dev
100.64.0.2
```

The name is public (anyone can look it up), but the address only works
inside the tailnet: outside the VPN it leads nowhere.

## 4. Caddy with the Cloudflare plugin

The standard Caddy download has no DNS plugins. `scripts/build-caddy.sh`
builds one with `xcaddy` inside Caddy's official builder image (no Go on the
laptop), at pinned versions, for the Pi (arm64).

💻 First run: the build itself worked, the last step didn't:

```console
$ scripts/build-caddy.sh 2.11.9 0.2.4
Unable to find image 'caddy:2.11.9-builder' locally
…
Digest: sha256:cda07fe9d82728c7ac44d844306d435e98131423dc7b114f05a8a8ecfff94707
…
go: added github.com/caddy-dns/cloudflare v0.2.4
go: added github.com/libdns/cloudflare v0.2.2
…
[INFO] Build complete: /out/caddy-2.11.9-cf0.2.4-linux-arm64
[INFO] Setting capabilities (requires admin privileges): [setcap cap_net_bind_service=+ep /out/caddy-2.11.9-cf0.2.4-linux-arm64]
unable to set CAP_SETFCAP effective capability: Operation not permitted
failed to setcap on the binary: exit status 1
```

The builder image has `XCADDY_SETCAP=1` by default: it tries to mark the
file "may bind port 443 without root", which needs root, and the script runs
the container as my user on purpose. The mark isn't needed: the systemd unit
grants exactly that one right (`AmbientCapabilities=CAP_NET_BIND_SERVICE`).
Fix: `-e XCADDY_SETCAP=0` in the script.

💻 Second run:

```console
$ scripts/build-caddy.sh 2.11.9 0.2.4
…
[INFO] Build complete: /out/caddy-2.11.9-cf0.2.4-linux-arm64

Built: /home/polcarboni/.cache/home-lab/caddy/caddy-2.11.9-cf0.2.4-linux-arm64
…: ELF 64-bit LSB executable, ARM aarch64, version 1 (SYSV), statically linked, Go BuildID=hjvbduVOxzBv9_NxEC1P/…, stripped
7b79a894189eff0a9a38e1fdaf11305486f389fbd78e17e368ccb9f39f514d4f  caddy-2.11.9-cf0.2.4-linux-arm64
```

Both runs produced the same Go build ID: with pinned versions and
`-trimpath`, the build is repeatable. 47 MB, one static file, no libraries
needed on the Pi.

## 5. Firewall: 443 on tailscale0

Rule 10 in `ansible/files/firewall/raspberrypi.nft`. Firewall change: an SSH
session to the Pi stayed open in another terminal until the new rules were
checked from a fresh login.

💻 Dry run: only rule 10 differs from what the Pi runs (the file is checked
with `nft -c` before it is installed):

```console
$ ansible-playbook firewall.yml --check --diff -K --limit raspberrypi
TASK [Rule file (checked with nft -c before it is installed)] ****
@@ -50,6 +50,10 @@
         iifname "tailscale0" tcp dport 8090 accept comment "lab-live web"

+        # 10. Lab site, HTTPS (ADR 0016). Only through the VPN; Caddy also
+        #     listens only on the Tailscale IP. Members may reach 443 (Tailscale policy).
+        iifname "tailscale0" tcp dport 443 accept comment "lab site"
+
…
raspberrypi                : ok=7    changed=2    unreachable=0    failed=0    skipped=4    rescued=0    ignored=0
```

🍓 After applying, from a **new** SSH session (so SSH still works with the
new rules):

```console
$ sudo nft list ruleset | grep 'dport 443'
# Warning: table ip filter is managed by iptables-nft, do not touch!
…
        iifname "tailscale0" tcp dport 443 accept comment "lab site"
```

(The warnings are about Tailscale's own iptables tables; the lab's rules are
in their own table, `inet lab`.)

💻 Positive and negative test **before Caddy exists**: how a connection fails
tells what the firewall does.

```console
$ curl -m 5 -sS https://lab.polcarboni.dev/
curl: (7) Failed to connect to lab.polcarboni.dev port 443 after 33 ms: Couldn't connect to server
$ curl -m 5 -sS https://192.168.0.x/           # the Pi's home network address
curl: (28) Connection timed out after 5002 milliseconds
```

| Path | Result | Meaning |
|---|---|---|
| Tailscale IP | Refused after 33 ms | Firewall lets it through; nothing listens on 443 yet |
| Home network | Timed out | Firewall drops it: 443 is VPN only |

## 6. Caddy and the look files: lab-site.yml

`lab-site.yml` fetches the last pushed website (read-only deploy key) into its
own folder, builds it, copies only `css/`, `js/`, `img/` to `/var/www/lab`,
then installs Caddy: binary (checksum shown), config with the Tailscale IP read
during the run, systemd service. The token file is only checked (root, `0600`),
never read by Ansible.

💻 First dry run: two things to fix in my playbook. It printed the whole
website stylesheet as a diff (1050 lines nobody reviews here), and it ended
with `failed=1`:

```console
$ ansible-playbook lab-site.yml --check --diff -K
…
    msg: Look from website 7f73051 (main)
…
    msg: Caddy 2.11.9 + cloudflare 0.2.4, sha256 7b79a894189eff0a9a38e1fdaf11305486f389fbd78e17e368ccb9f39f514d4f
…
+https://lab.polcarboni.dev {
+    bind 100.64.0.2
…
TASK [Caddy enabled at boot and running] ****
fatal: [raspberrypi]: FAILED! => … 'Could not find the requested service caddy: host'
...ignoring

RUNNING HANDLER [Restart caddy] ****
fatal: [raspberrypi]: FAILED! => … 'Could not find the requested service caddy: host'

raspberrypi                : ok=25   changed=9    unreachable=0    failed=1    skipped=0    rescued=0    ignored=1
```

In a dry run the service doesn't exist yet; the task was marked to ignore
that, the restart handler wasn't. Fix: the same `ignore_errors` in check mode
on the handler, and `diff: false` on the look files. Dry run again:

```console
raspberrypi                : ok=26   changed=8    unreachable=0    failed=0    skipped=0    rescued=0    ignored=2
```

Then applied. 🍓 Caddy runs and listens **only** on the Tailscale IP:

```console
$ systemctl status caddy --no-pager | head -5
● caddy.service - Caddy, lab site (ADR 0016)
     Loaded: loaded (/etc/systemd/system/caddy.service; enabled; preset: enabled)
     Active: active (running) since Wed 2026-12-02 23:13:10 CET; 47s ago
$ sudo ss -tlnp | grep ':443'
LISTEN 0      4096                            100.64.0.2:443        0.0.0.0:*    users:(("caddy",pid=532267,fd=3))
$ sudo journalctl -u caddy --no-pager | grep -iE 'certificate obtained|error' | tail -5
… caddy[532124]: {"level":"info",…,"msg":"creating new account because no account for configured email is known to us",…,"error":"open /var/lib/caddy/caddy/acme/…/default.json: no such file or directory"}
… caddy[532267]: {"level":"info",…,"logger":"tls.obtain","msg":"certificate obtained successfully","identifier":"lab.polcarboni.dev","issuer":"acme-v02.api.letsencrypt.org-directory"}
```

The `"error"` field on the first lines is at `info` level: no Let's Encrypt
account existed yet, so Caddy created one (first start only). The certificate
came about 16 s after the start, through the DNS-01 record: no port open to
the internet at any point.

💻 In the browser: `https://lab.polcarboni.dev` with a padlock, no warning,
showing the live view (still the old page: the new one comes next).

## 7. The new live view page

The new page (website look, still mountain layers, users table) loads its
look from `/css/`, `/js/`, `/img/`, which only Caddy serves; so it went live
only now. `--tags viewer`: only the Pi's viewer part, the agents untouched.

💻 Dry run: two tasks change, `web.py` (an unused preview option) and the page
(`index.html`, `app.js`); the restart handler is skipped in a dry run:

```console
$ ansible-playbook live-view.yml --tags viewer --check --diff -K
…
RUNNING HANDLER [Restart web page if running] ****
skipping: [raspberrypi]

raspberrypi                : ok=13   changed=2    unreachable=0    failed=0    skipped=1    rescued=0    ignored=0
```

Applied; reloading `https://lab.polcarboni.dev` shows the new page: the
website's header with a lab menu, sun/moon and pull chain, still mountains,
both servers live, and the users table per card.

**A stale `app.js`.** At first the browser still ran the **old** `app.js`
(the users table said "coming soon"), even after a normal reload: web.py
sent the page and `app.js` without `Cache-Control`, so the browser decided
by itself how long its copy was good. Fix in web.py (commit `304a66f`):
`Cache-Control: no-cache`, i.e. "keep a copy, but ask before using it".

The next day, while writing this up, the header was **missing** on the live
site:

```console
$ curl -sSI https://lab.polcarboni.dev/app.js | grep -iE '^(HTTP|cache-control)'
HTTP/2 200
```

🍓 The installed file was still the old one (the deploy had run before the
commit):

```console
$ grep -c NO_CACHE /opt/lab-live/app/web.py
0
```

💻 Dry run: only `web.py` differs (the page files were already current):

```console
$ ansible-playbook live-view.yml --tags viewer -K --check --diff
TASK [Viewer program] ****
--- before: /opt/lab-live/app/web.py
+++ after: /home/polcarboni/home-lab/services/live-view/app/web.py
+NO_CACHE = {"Cache-Control": "no-cache"}
-    return web.FileResponse(request.app["page"])   # read on every request: edit + F5 is enough
+    return web.FileResponse(request.app["page"], headers=NO_CACHE)   # read on every request: edit + F5 is enough
…
changed: [raspberrypi] => (item=web.py)
…
raspberrypi                : ok=13   changed=1    unreachable=0    failed=0    skipped=1    rescued=0    ignored=0
```

Applied (`changed=2`: the file, and the restart of the running web.py, since
a page was open). Now the header arrives, and an unchanged file still costs
only a short `304 Not Modified`, not a new download:

```console
$ curl -sSI https://lab.polcarboni.dev/app.js | grep -iE '^(HTTP|cache-control)'
HTTP/2 200
cache-control: no-cache
$ curl -sS -o /dev/null -w '%{http_code}\n' -H 'If-None-Match: "18ed8fadf11991b0-1a9f"' https://lab.polcarboni.dev/app.js
304
```

Lesson: check a fix **on the live system** (here: the header from outside),
not only in the repo.

## 8. Members: "this name doesn't exist"

Another VPN user, with Tailscale correctly connected, got
`DNS_PROBE_FINISHED_NXDOMAIN`: their browser was told the name doesn't exist.
My phone on mobile data opened the page fine.

💻 The record itself is fine on every big public resolver:

```console
$ for s in 1.1.1.1 8.8.8.8 9.9.9.9; do printf "%-8s " $s; dig +short lab.polcarboni.dev A @$s; done
1.1.1.1  100.64.0.2
8.8.8.8  100.64.0.2
9.9.9.9  100.64.0.2
$ resolvectl query lab.polcarboni.dev
lab.polcarboni.dev: 100.64.0.2                            -- link: wlp3s0
```

So the difference is **which DNS server is asked**. Many home routers and
some ISPs drop answers that point to a private-looking address (protection
against "DNS rebinding"), and report the name as not existing. My router and
my mobile carrier let the answer through; the member's network didn't. The
`100.x` address of the Pi is exactly such an answer.

**Fix: split DNS in the Tailscale console.** ☁️ Tailscale admin → DNS →
Nameservers → Add nameserver → Custom: `1.1.1.1`, **Restrict to domain**
`lab.polcarboni.dev`. Every tailnet device that uses Tailscale's DNS settings
(the default) now asks Cloudflare for this one name, through Tailscale, past
the router; every other name resolves as before. A second entry for
`lab.polcarboni.com` was added at the same time, for a planned redirect:
DNS comes **before** any redirect, so that name must resolve too (it has no
record yet). Names under an entry are included (`www.lab.…`); paths
(`/live/`) are not DNS at all.

💻 The same lookup now goes through Tailscale:

```console
$ resolvectl query lab.polcarboni.dev
lab.polcarboni.dev: 100.64.0.2               -- link: tailscale0
$ resolvectl query lab.polcarboni.com
lab.polcarboni.com: Name 'lab.polcarboni.com' not found
```

The member reloaded (after restarting the browser, which had cached the
"doesn't exist" answer): the page opened. Rollback: remove the nameserver
entries in the console.

Rule from this: **every name that points to a `100.x` address needs its own
split DNS entry**; names pointing to Cloudflare (the public website) don't.

## 9. Tests: what must work, what must be refused

Done on 2026-12-14 (the lab site had then run for two weeks; the live view had
moved to `/live-view/`).

🍓 Caddy listens on the Tailscale address only:

```console
$ sudo ss -tlnp | grep ':443'
LISTEN 0      4096      100.64.0.2:443        0.0.0.0:*    users:(("caddy",pid=…,fd=3))
```

💻 Positive: the look file comes through Caddy, over the VPN:

```console
$ curl -sI https://lab.polcarboni.dev/css/style.css | head -1
HTTP/2 200
```

💻 Negative: nothing answers on port 80 (curl gives up after 5 s, exit 28):

```console
$ curl -m 5 -sI http://lab.polcarboni.dev; echo "exit $?"
exit 28
```

📱 Negative: a phone with Tailscale **off** doesn't load `https://lab.polcarboni.dev`.

## Result

| | Before | After |
|---|---|---|
| Address | `http://raspberrypi:8090` (failed at home) | `https://lab.polcarboni.dev`, from any network with the VPN on |
| Certificate | none | Let's Encrypt, DNS-01, no port open to the internet |
| Reachable from | tailnet, port in the URL | tailnet only, Caddy bound to the Tailscale address, 443 on `tailscale0` only |
| Cloudflare token | — | DNS Edit + Zone Read, one zone, file readable by root only |
| Members behind strict routers | name "doesn't exist" | split DNS for the one name |

## What I learned

- **A public name can point into a private network.** The DNS record is
  public, but the `100.x` address leads nowhere outside the tailnet.
- **Least privilege needs the real list of rights.** The "Edit zone DNS"
  template missed Zone Read, which the plugin needs.
- **Some routers drop DNS answers with private-looking addresses.** One split
  DNS entry per such name fixes it for every member.
- **Caching needs a rule.** Without `Cache-Control`, a browser may keep an old
  `app.js` after an update; `no-cache` makes it ask first.

## Later

- 2026-12-04: port 8090 closed; `web.py` listens on `127.0.0.1` only, behind
  Caddy ([ADR 0019](../adr/0019-lab-users-page.md) phase 1). `/` became a home
  page; the live view is at `/live-view/` since 2026-12-14.
- 📝 Planned: `lab.polcarboni.com` redirects to `lab.polcarboni.dev` (its split DNS
  entry exists, the DNS record not yet).
