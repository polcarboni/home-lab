# Runbook: lab site (`lab.polcarboni.dev`, VPN only)

Goal: `https://lab.polcarboni.dev` opens the lab's web pages (today: the live
view) with a trusted certificate, **only over the VPN**, in the website's look
([ADR 0016](../adr/0016-vpn-only-lab-site.md)).

Status: applied 2026-12-02 (sections 2–4); split DNS (section 2.5) added
2026-12-03. Tests of section 5: still to do.

## 1. How it works

```
browser on the tailnet ── https://lab.polcarboni.dev
   │  DNS (Cloudflare, "DNS only"): lab → the Pi's Tailscale IP
   ▼
Pi, Tailscale IP :443 ── Caddy (certificate: Let's Encrypt, DNS-01 via the Cloudflare API)
   ├─ /css/*, /js/*, /img/*  → /var/www/lab/   (the website's look, copied)
   └─ everything else        → 127.0.0.1:8090  (live view, web.py)
```

| Who / from where | Result |
|---|---|
| Tailnet device (admin or member) | ✅ the page |
| Home network, VPN off | ❌ times out: Caddy listens only on the Tailscale IP, firewall allows 443 only on `tailscale0` |
| Internet | ❌ the name points to a `100.x` address, which leads nowhere outside the tailnet |

**Repo file → server:**

| File in the repo | Becomes / does |
|---|---|
| `ansible/lab-site.yml` | The playbook: look files (`--tags look`) and Caddy (`--tags caddy`) |
| `ansible/inventory.ini` `[lab_site]` (`lab_site_domain`) | Which host, which name |
| `ansible/group_vars/lab_site.yml` | Folders, Caddy versions, token file path |
| `ansible/templates/Caddyfile.j2` | `/etc/caddy/Caddyfile` (Tailscale IP filled in during the run, never stored in the repo) |
| `ansible/templates/caddy.service.j2` | `/etc/systemd/system/caddy.service` (user `caddy`, read-only system, only port 443) |
| `scripts/build-caddy.sh` | Laptop: builds the Caddy binary with the Cloudflare plugin (Docker) |
| `ansible/files/firewall/raspberrypi.nft`, rule 10 | `443` open on `tailscale0` (applied by `firewall.yml`) |
| Website repo (pushed `main`) | `css/`, `js/`, `img/` → `/var/www/lab/` |

**Not in the repo, by hand (section 2):** the Cloudflare token (on the Pi
only), the DNS record (Cloudflare dashboard), the Caddy binary (laptop,
`~/.cache/home-lab/caddy/`).

`website.yml` is not used or changed: `lab-site.yml` fetches and builds the
website in its own folder (`~/.cache/home-lab/lab-site-build`), and copies
only the look folders to the lab site. The public site is never touched.

All Ansible commands run on the **laptop**, from `~/home-lab/ansible`.

---

## 2. Once, by hand

### 2.1 Cloudflare token (for the certificate)

Caddy proves to Let's Encrypt that it owns the name by creating a temporary
DNS record (`_acme-challenge.lab…`). For that it needs a token that may edit
DNS, **for this one domain only**.

The Cloudflare plugin needs two permissions on the zone: **read the zone**
(to find `polcarboni.dev`'s ID) and **edit its DNS** (the temporary record).

Open `https://dash.cloudflare.com/profile/api-tokens` → **Create Token**. The
dashboard's form (2026-12) has four parts:

| Field | Value |
|---|---|
| Token name | `caddy-lab-dns` (any name that says what it is for) |
| Policies | Resource: **Specific zone `polcarboni.dev`** (not all zones). Permissions: **Zone: Read** and **DNS: Edit** |
| Expiration | Empty (no end date): Caddy renews the certificate every ~60 days and needs the token then. Revoke it by hand if it ever leaks |
| IP address filtering | Empty: the home connection's public address can change |

Create it and copy it (shown only once). Never paste it into a chat, a
commit or a shell command.

**Expected:** the token's summary lists only `polcarboni.dev`, with Zone Read
and DNS Edit; no "All zones".

(Older dashboards: profile → **API Tokens** → **Create Token** → template
**Edit zone DNS**, then add **Zone · Zone · Read** next to the template's
**Zone · DNS · Edit**, zone resources `Include · Specific zone · polcarboni.dev`.)

### 2.2 Token on the Pi

On the Pi. `nano` keeps the token out of the shell history:

```bash
sudo install -d -m 0755 /etc/caddy
sudo install -m 0600 -o root -g root /dev/null /etc/caddy/cloudflare.env
sudo nano /etc/caddy/cloudflare.env
```

Write one line, save (`Ctrl+O`, `Enter`, `Ctrl+X`):

```
CLOUDFLARE_API_TOKEN=paste-the-token-here
```

**Check:**

```bash
sudo ls -l /etc/caddy/cloudflare.env      # -rw------- 1 root root  ...
cat /etc/caddy/cloudflare.env             # Permission denied (as your user: good)
```

The playbook stops if the file is missing, not owned by root or not `0600`.

### 2.3 DNS record

1. On the Pi: `tailscale ip -4` → its Tailscale IPv4 (`100.x.y.z`).
2. Cloudflare dashboard → `polcarboni.dev` → **DNS** → **Records** → **Add record**:

| Field | Value |
|---|---|
| Type | `A` |
| Name | `lab` |
| IPv4 address | the Pi's Tailscale IP |
| Proxy status | **DNS only** (grey cloud). Proxied would send the traffic through Cloudflare, which can't reach a `100.x` address |
| TTL | Auto |

**Check** (laptop):

```bash
dig +short lab.polcarboni.dev     # the Pi's Tailscale IP (100.x.y.z)
```

Section 2.5 (split DNS) is needed too: without it, some members' routers
refuse this answer.

### 2.4 Caddy binary

On the laptop, from `~/home-lab` (versions as in `group_vars/lab_site.yml`):

```bash
scripts/build-caddy.sh 2.11.9 0.2.4
```

Downloads the image `caddy:2.11.9-builder` and builds for the Pi (a few minutes
the first time). **Expected:** last lines `Built: …/caddy-2.11.9-cf0.2.4-linux-arm64`,
`ELF 64-bit … ARM aarch64`, and a `sha256` line. The playbook shows the same
checksum before copying.

---

### 2.5 Split DNS in the Tailscale console (for members)

Many home routers and some ISPs drop DNS answers that point to a
private-looking address (protection against "DNS rebinding") and report the
name as not existing: the browser shows `DNS_PROBE_FINISHED_NXDOMAIN`, although
Tailscale is connected. Seen 2026-12-03 with a member
([write-up 05](../portfolio/05-lab-site.md), step 8).

Fix: tailnet devices ask Cloudflare for **these names only**, through Tailscale.
Tailscale admin console → **DNS** → **Nameservers** → **Add nameserver** →
**Custom**, once per name:

| Nameserver | Restrict to domain (split DNS) | Why |
|---|---|---|
| `1.1.1.1` | `lab.polcarboni.dev` | The lab site |
| `1.1.1.1` | `lab.polcarboni.com` | Planned redirect to `.dev`; added before its record exists. DNS comes before the redirect, so this name must resolve too |

- An entry covers the name and every name under it (`www.lab.…`). Paths
  (`/live/`, `/admin/`) are not DNS: nothing to add for new pages.
- **Rule:** every name that points to a `100.x` address gets its own entry.
  Names pointing to Cloudflare (the public website) don't need one.
- Devices must have **Use Tailscale DNS** on (the default; Linux:
  `tailscale set --accept-dns=true`).

**Check** (laptop, VPN on):

```bash
resolvectl query lab.polcarboni.dev     # the Pi's Tailscale IP, "-- link: tailscale0"
resolvectl query lab.polcarboni.com     # "not found" until its record exists
```

Before the change the first line ended in `-- link: wlp3s0` (the Wi-Fi
router answered). **Rollback:** remove the entries in the console.

## 3. Firewall: open 443 on `tailscale0`

Rule 10 in `files/firewall/raspberrypi.nft`. Firewall change: **keep an SSH
session to the Pi open** until the check below passes from a new session.

```bash
ansible-playbook firewall.yml --check --diff -K --limit raspberrypi   # dry run: only rule 10 added
ansible-playbook firewall.yml --diff -K --limit raspberrypi
```

**Check** (new session): `ssh raspberrypi` still works, and

```bash
sudo nft list ruleset | grep 'dport 443'   # iifname "tailscale0" tcp dport 443 accept comment "lab site"
```

**Rollback:** remove rule 10 from the file, run `firewall.yml` again.

---

## 4. Apply the playbook

```bash
ansible-playbook lab-site.yml --check --diff -K   # dry run
ansible-playbook lab-site.yml --diff -K           # apply
```

**Expected (dry run):** `Look from website <commit> (main)`, the look folders and
the Caddy files as new, the Caddy checksum line. The last task (*Caddy enabled
at boot and running*) fails and is *ignored* (the service doesn't exist yet in
a dry run). **Real run:** `failed=0`, `ignored=0`.

The first start asks Let's Encrypt for the certificate (DNS-01): it takes
up to about a minute.

## 5. Check

On the Pi:

```bash
systemctl status caddy --no-pager                     # active (running)
sudo ss -tlnp | grep ':443'                           # only <Tailscale IP>:443, users:(("caddy",…))
journalctl -u caddy --no-pager | grep -i 'certificate obtained'   # one line, for lab.polcarboni.dev
```

**Positive tests** (laptop, VPN on):

| Test | Expected |
|---|---|
| Open `https://lab.polcarboni.dev` in the browser | The live view, padlock (Let's Encrypt), no warning |
| `curl -sI https://lab.polcarboni.dev/css/style.css \| head -1` | `HTTP/2 200` |
| Phone with Tailscale, as a member | The live view |
| A member on their home network (router that blocks `100.x` answers) | The live view (section 2.5) |

**Negative tests:**

| Test | Expected |
|---|---|
| Phone: Tailscale **off**, open `https://lab.polcarboni.dev` | Fails (times out) |
| Laptop: `curl -m 5 -sI http://lab.polcarboni.dev` (port 80) | No answer (Caddy has no port 80) |
| Laptop, at home: `curl -m 5 -sI --resolve lab.polcarboni.dev:443:<Pi home IP> https://lab.polcarboni.dev` | Times out (not on the home network) |
| `curl -sI https://lab.polcarboni.dev/index.html` | Comes from the live view, not a website page (only `css/`, `js/`, `img/` are copied) |

---

## 6. The website's look on lab pages

How lab pages use the website's style, but with their own elements and layout:

| Layer | What | Where it comes from | Edited where |
|---|---|---|---|
| 1. Look | `/css/style.css`, `/js/theme.js`, `/js/mountains.js`, `/js/pull-chain.js`, `/img/` | Copied from the website build by `lab-site.yml --tags look` | **Only in the website repo**, never on the lab side |
| 2. Lab components | Cards, tables, status colours… | Lab code | Lab |
| 3. Page | The page's layout and data (live view; later admin pages) | Lab code | Lab |

Rules for a lab page:

- **Load the look** like the website does (`site/_includes/base.njk` in the
  website repo): `style.css`, then `theme.js` and `mountains.js`, then
  `pull-chain.js` with `defer`.
- **Use the website's header shape**: `<header><a class="name" href="/">…</a><nav>…</nav></header>`.
  `theme.js` adds the sun/moon button into `header nav`; `pull-chain.js` hangs
  from that button. The menu links themselves are the lab's own.
- **Lab components use only the website's variables** (`--bg`, `--text`,
  `--text-soft`, `--muted`, `--line`, `--card-border`, `--hover-shadow`, …),
  never fixed colours. Then a colour change or dark mode on the website
  reaches the lab by itself.
- **Lab class names start with `lab-`**, so a future website class can't clash.
- **Leave out or change a part in the lab page only**, never in the copied
  files: the lab's `<style>` comes after `style.css` and wins. Example: the
  live view keeps the website's mountain layers (with their sideways shifts)
  but freezes them (`.mountain-layer { transform: … !important }`), so they
  don't move while scrolling.

**The contract: website names the lab relies on.** Values (colours, fonts,
spacing) can change freely on the website and reach the lab. Renaming or
removing one of these needs a matching lab change:

| Website name | Used by the lab for | If renamed or removed |
|---|---|---|
| `/css/style.css`, `/js/theme.js`, `/js/mountains.js`, `/js/pull-chain.js` | The look | Lab page without it |
| `header` > `a.name` + `nav` | Where `theme.js` puts the sun/moon button | No theme button |
| `--bg`, `--text`, `--muted`, `--line` | Lab component colours | Default colours |
| `.mountain-layer`, `--lift` | Freezing the mountains (live view) | Mountains move again |
| `/img/favicon.svg` | Tab icon (live view) | No icon in the tab |
| `button.button`, `aria-disabled` | Pill buttons of the graph range selector (live view) | Plain browser buttons |

Copied **values** (not names; a website change does not reach the lab, update
by hand if wanted): the cards' background blur `blur(14px)`, from the
website's framed cards (`.project`, …). The icon link's `?v=7` is copied too:
when the website raises it (new icon), raise it in the lab page so browsers
fetch the new one.

**Preview on the laptop** (no Pi, no Caddy): `web.py --look DIR` serves the
look files itself ([live view README](../../services/live-view/README.md),
"Preview the page"). `DIR` = `~/.cache/home-lab/website-deploy/_site` (what is
live) or `~/website/_site` (your unpushed website work).

**Update the look after a website change:** push the website, then

```bash
ansible-playbook lab-site.yml --diff -K --tags look
```

The website version in use is on the Pi: `cat /var/lib/lab-site/look-version`.
Files deleted from the website stay in `/var/www/lab/` until removed by hand.

## 7. Update Caddy

1. Latest version: `gh api repos/caddyserver/caddy/releases/latest -q .tag_name`,
   plugin: `gh api repos/caddy-dns/cloudflare/tags -q '.[0].name'`.
2. Change `caddy_version` / `caddy_cloudflare_version` in `group_vars/lab_site.yml`.
3. `scripts/build-caddy.sh <caddy> <plugin>`, then `lab-site.yml --tags caddy` (dry run, apply).
4. Check: section 5. **Rollback:** the old versions back in `group_vars`, run again
   (the old binary is still in `~/.cache/home-lab/caddy/`).

## 8. Rollback (remove the lab site)

On the Pi:

```bash
sudo systemctl disable --now caddy
sudo rm /etc/systemd/system/caddy.service /usr/local/bin/caddy /etc/caddy/Caddyfile
sudo systemctl daemon-reload
sudo rm -r /var/www/lab /var/lib/lab-site /var/lib/caddy
sudo userdel caddy
sudo rm /etc/caddy/cloudflare.env && sudo rmdir /etc/caddy
```

Then: firewall rule 10 out (section 3; rule 9 since ADR 0019 phase 1), the `lab` DNS record deleted, the
split DNS entries removed (section 2.5), and the token **revoked** in Cloudflare (API Tokens → … → Delete).
Since [ADR 0019](../adr/0019-lab-users-page.md) phase 1 the live view listens
on `127.0.0.1:8090` only, so without Caddy **it is unreachable**: revert that
phase first ([lab users runbook](lab-users.md)) to reach it directly again.

## 9. Troubleshooting

| Symptom | Likely cause | Check |
|---|---|---|
| Caddy restarts at boot, `cannot assign requested address` | Tailscale IP not up yet | Normal for a few seconds: `Restart=on-failure` tries again every 5 s |
| No certificate, `401` / `403` from Cloudflare in the log | Token wrong or not limited to the right zone | Section 2.1, token file content |
| Certificate takes long, "propagation" in the log | DNS-01 record not yet visible | Wait a minute; Caddy checks on `1.1.1.1` |
| Browser: name not found, for everyone | DNS record missing, or **Proxied** | Section 2.3, `dig +short lab.polcarboni.dev` |
| Browser: name not found (`DNS_PROBE_FINISHED_NXDOMAIN`) for some members only | Their router drops answers pointing to `100.x`; or their browser still remembers an old "not found" | Section 2.5; "Use Tailscale DNS" on in their Tailscale app; close and reopen the browser |
| Page without the look | Look files not on the Pi | `ls /var/www/lab/css/style.css`; run `lab-site.yml --tags look` |
| `502` from Caddy | Live view socket not listening | `systemctl status lab-live-web.socket` |
