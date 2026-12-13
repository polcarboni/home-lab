# Runbook: public website (`polcarboni.dev`)

Goal: a public static site served by the Pi through a Cloudflare Tunnel, with
no open port ([ADR 0011](../adr/0011-public-website-cloudflare-tunnel.md)).
`polcarboni.com` redirects to `polcarboni.dev`.

Status: done. Steps 1–3 tested 2026-11-23 (`https://polcarboni.dev` live),
step 4 (redirects) tested 2026-11-25.

## 1. Web server (nginx, loopback only)

Playbook `ansible/website.yml`, inventory group `[website]`
(`website_domain`, `website_listen=127.0.0.1:8080`). Site files:
the **last pushed version** of the private website repo, fetched and built on
the laptop by the playbook (section 7, [ADR 0015](../adr/0015-website-from-private-repo.md));
needs Node + npm on the laptop. `_site/` is what gets copied; the `/tube/` and
`/translate/` pages come from its `tools/` folder.

From `ansible/` on the laptop:

```bash
ansible-playbook website.yml --check --diff -K   # dry run
ansible-playbook website.yml --diff -K           # apply
```

| Test | On | Command | Expected |
|---|---|---|---|
| ✅ Page served locally | Pi | `curl -s http://127.0.0.1:8080/ \| grep '<h1>'` | `<h1>polcarboni.dev</h1>` |
| ✅ Listens on loopback only | Pi | `sudo ss -ltnp \| grep nginx` | Only `127.0.0.1:8080`, no `0.0.0.0:80` / `[::]:80` |
| ❌ Not reachable from the network | Laptop | `curl -m 5 http://raspberrypi:8080/` | Fails (refused or timeout) |
| ❌ No default site | Laptop | `curl -m 5 http://raspberrypi/` | Fails |

✅ 2026-11-23: all four tests pass; second run `changed=0`.

> **Lesson (first apply):** nginx kept running with Debian's default site on
> `:80` because the reload never happened: the `nginx -t` handler had
> `changed_when: false`, so its `notify` to the reload handler never fired.
> Fix: both handlers `listen: Reload nginx` and run in order. The host
> firewall blocked `:80` from the network the whole time (both laptop tests
> timed out). If nginx ever shows `:80`: `sudo nginx -t && sudo systemctl reload nginx`.

**Rollback:** on the Pi,

```bash
sudo systemctl disable --now nginx
sudo apt purge nginx nginx-common
sudo rm -rf /var/www/polcarboni.dev
```

Then remove `[website]` from the inventory (or revert the commit). Nothing
else depends on nginx yet.

## 2. Create the tunnel (Cloudflare dashboard)

1. **Zero Trust** → **Networks** → **Tunnels** → **Create a tunnel** →
   **Cloudflared**, name `raspberrypi`. The OS shown on the next page doesn't
   matter: the token is the same in every install command.
2. Copy the whole install box into `ansible/secrets/paste.tmp` (gitignored), then:

   ```bash
   cd ~/home-lab/ansible/secrets
   grep -o 'eyJ[A-Za-z0-9_=+/-]*' paste.tmp | head -1 > cloudflared-token
   rm paste.tmp && chmod 600 cloudflared-token
   ```

3. Check it without showing it:

   ```bash
   wc -l -c cloudflared-token          # 1 line, ~185 characters
   base64 -d cloudflared-token 2>/dev/null | python3 -c 'import json,sys; print(sorted(json.load(sys.stdin)))'
   # ['a', 's', 't']
   ```

4. **Public hostname:** `polcarboni.dev` (no subdomain, no path) → `HTTP` →
   `localhost:8080`.

The token is the tunnel's password: never in the chat, never committed. No
Ansible Vault yet (accepted risk, [current development](../current-development.md)).

## 3. cloudflared on the Pi

Second play of `website.yml`: Cloudflare's apt repository, `cloudflared`, the
token in `/etc/cloudflared/tunnel.env` (root only, `no_log`), and a systemd
service with a throw-away user. Metrics on `127.0.0.1:20241` only
(`cloudflared_metrics` in the inventory).

| Test | On | Command | Expected |
|---|---|---|---|
| ✅ Tunnel connected | Dashboard | Networks → Tunnels | `raspberrypi`: **Healthy** |
| ✅ Service running | Pi | `systemctl status cloudflared --no-pager` | `active (running)`, log lines `Registered tunnel connection` |
| ✅ No token in the output | Laptop | the playbook output | `Tunnel token` task shows `censored` / no diff |
| ✅ Token not on the command line | Pi | `ps -o args= -C cloudflared` | No `eyJ…` |
| ❌ Nothing new listening for the network | Pi | `sudo ss -ltnup \| grep cloudflared` | TCP: only `127.0.0.1:20241`. Plus a few `udp UNCONN *:<random port>`: the tunnel's own outgoing QUIC connections; the firewall only lets in replies to them (rule 1) |

✅ 2026-11-23: tunnel **Healthy**; page opens on a phone on mobile data (Wi-Fi and
Tailscale off); `curl -I https://polcarboni.dev` → `200`, `server: cloudflare`, nginx's
headers present; `grafana.` / `live.` / `www.polcarboni.dev` have no DNS record.

**Rollback:** on the Pi,

```bash
sudo systemctl disable --now cloudflared
sudo rm /etc/systemd/system/cloudflared.service && sudo systemctl daemon-reload
sudo rm -rf /etc/cloudflared
```

The site is offline from the internet at once (nginx stays, loopback only).
To remove the tunnel itself: dashboard → Tunnels → `raspberrypi` → Delete.
If the token may have leaked: delete the tunnel (the old token stops working)
and create a new one (step 2).

## 4. Redirects (Cloudflare dashboard only)

Everything goes to `https://polcarboni.dev`, keeping the path
(`polcarboni.com/cv` → `polcarboni.dev/cv`). Nothing changes on the Pi.

**4.1 DNS records** (the redirect needs a proxied name; `192.0.2.1` is a
documentation address that goes nowhere: Cloudflare answers first):

| Zone | Type | Name | Content | Proxy |
|---|---|---|---|---|
| `polcarboni.com` | `A` | `@` | `192.0.2.1` | Proxied (orange) |
| `polcarboni.com` | `A` | `www` | `192.0.2.1` | Proxied (orange) |
| `polcarboni.dev` | `A` | `www` | `192.0.2.1` | Proxied (orange) |

**4.2 Redirect rules** (zone → **Rules** → **Redirect Rules** → Create →
**Wildcard pattern**, `301`, preserve query string on). Cloudflare wants the
protocol first and no `*` glued to a domain name, so: one rule per name, the
only `*` is the path (`${1}`). Plain `http` is handled by 4.3 first.
No space before `https` in either box: Cloudflare then says the protocol
is missing and does not save the rule (the name answers `522`).

| Zone | Rule | Request URL | Target URL |
|---|---|---|---|
| `polcarboni.com` | `com to dev` | `https://polcarboni.com/*` | `https://polcarboni.dev/${1}` |
| `polcarboni.com` | `www com to dev` | `https://www.polcarboni.com/*` | `https://polcarboni.dev/${1}` |
| `polcarboni.dev` | `www to root` | `https://www.polcarboni.dev/*` | `https://polcarboni.dev/${1}` |

**4.3 HTTPS only** (both zones): **SSL/TLS** → **Edge Certificates** →
**Always Use HTTPS** → on.

| Test | Command (laptop) | Expected |
|---|---|---|
| ✅ `.com` | `curl -sI https://polcarboni.com/cv \| grep -iE '^HTTP\|^location'` | `301`, `location: https://polcarboni.dev/cv` |
| ✅ `www.com` | same with `https://www.polcarboni.com/` | `301` → `https://polcarboni.dev/` |
| ✅ `www.dev` | same with `https://www.polcarboni.dev/` | `301` → `https://polcarboni.dev/` |
| ✅ `http` | `curl -sI http://polcarboni.dev/ \| grep -iE '^HTTP\|^location'` | `301` → `https://polcarboni.dev/` |
| ✅ `http` + `.com` | `curl -sIL http://polcarboni.com/cv \| grep -iE '^HTTP\|^location'` | `301` → `https://polcarboni.com/cv`, then `301` → `https://polcarboni.dev/cv`, then `404` (`/cv` doesn't exist yet: the redirect itself worked) |
| ✅ The site itself | `curl -sI https://polcarboni.dev/ \| head -1` | `200` (no redirect loop) |

✅ 2026-11-25: all six tests pass.

**Rollback:** delete the three redirect rules and the three `192.0.2.1`
records; turn Always Use HTTPS off. `polcarboni.dev` itself is not affected.

## 5. Security headers (nginx, `ansible/templates/nginx-website.conf.j2`)

Applied and checked 2026-11-25. Deploy with `website.yml` (step 1).

| Header | Value | Protects against |
|---|---|---|
| `Content-Security-Policy` | `default-src 'self'; img-src 'self' https://i.ytimg.com https://covers.openlibrary.org https://archive.org https://*.us.archive.org; object-src 'none'; base-uri 'self'; form-action 'none'; frame-ancestors 'none'` (book covers: Open Library redirects to archive.org) | Injected scripts (only this site may load code); clickjacking (no framing) |
| `Permissions-Policy` | `camera=(), microphone=(), geolocation=(), payment=(), usb=()` | Pages or embeds asking for features the site never uses |
| `Strict-Transport-Security` | `max-age=31536000` (no `includeSubDomains`) | Plain-HTTP first requests (`.dev` is HTTPS-only in browsers anyway) |
| `X-Content-Type-Options` | `nosniff` | Browsers guessing file types |
| `Referrer-Policy` | `strict-origin-when-cross-origin` | Full page addresses leaking to other sites |

A new page that needs an outside source (a script, a font, an embedded
player) must be allowed in the CSP first, or the browser blocks it: the
console (F12) names what was blocked.

### WebAssembly on the tensor-lib page (`/projects/tensor-lib/`)

The tensor-lib "Try it" demo runs the library as WebAssembly in the visitor's
browser. The site CSP blocks that, so the grids never get numbers (the
console says: "… violates … script-src … 'wasm-unsafe-eval' …").

Status: applied 2026-12-05 (dry run diff: only the new `location` block;
`nginx -t` ok; a second run from `main`: `changed=0`). All six tests
pass (Firefox for the browser ones). Write-up:
[portfolio 06](../portfolio/06-csp-webassembly.md).

Only this page gets its own CSP (`wasm_csp` in the template):

| Page | CSP |
|---|---|
| `/projects/tensor-lib/` | the site CSP + `; script-src 'self' 'wasm-unsafe-eval'` |
| every other page | the site CSP, unchanged |

| What `'wasm-unsafe-eval'` allows | What it still blocks |
|---|---|
| Compiling WebAssembly; the `.wasm` file itself must come from `'self'` | `eval()`, `new Function()`, inline scripts, scripts from other sites |

The demo's loader is built without `eval` (`-sDYNAMIC_EXECUTION=0`), so
nothing else is needed. Why only this page: the other pages run no
WebAssembly, so they don't need the extra right.

```bash
cd ~/home-lab/ansible
ansible-playbook website.yml --check --diff -K   # 1. dry run: only the new location block changes
ansible-playbook website.yml --diff -K           # 2. apply (nginx -t runs before the reload)
```

| Test | Command / action | Expected |
|---|---|---|
| ✅ Demo page CSP | `curl -sI https://polcarboni.dev/projects/tensor-lib/ \| grep -i content-security` | ends with `script-src 'self' 'wasm-unsafe-eval'` |
| ✅ Demo works | Browser, Ctrl+F5 on the tensor-lib page, F12 → Console | Grids show numbers; no CSP errors |
| ✅ `.wasm` type | `curl -sI https://polcarboni.dev/projects/tensor-lib/demo/<folder>/tensor-lib.wasm \| grep -i content-type` | `application/wasm` (else the browser falls back to a slower load with a console warning) |
| ✅ Other headers kept | first curl, with the five-header grep below | 5 lines |
| ❌ Other pages unchanged | `curl -sI https://polcarboni.dev/ \| grep -i content-security` | no `wasm-unsafe-eval` |
| ❌ `eval` still blocked | On the demo page, console: `eval('1+1')` | "refused to evaluate … 'unsafe-eval'" error |

**Rollback:** delete the `location /projects/tensor-lib/` block and the
`wasm_csp` line from the template, deploy again (the demo stops loading,
the rest of the site is unaffected).

| Test | Command / action | Expected |
|---|---|---|
| ✅ All five headers | `curl -sI https://polcarboni.dev/ \| grep -iE 'content-security\|permissions-policy\|strict-transport\|x-content-type\|referrer-policy'` | 5 lines |
| ✅ Site works | Browser, Ctrl+F5, F12 → Console | Covers and music window work; no CSP errors |
| ✅ No hidden files, no listings | `curl -s -o /dev/null -w '%{http_code}\n' https://polcarboni.dev/.git/config` (and `/.env`, `/img/`) | `404` / `404` / `403` |
| ✅ Redirects keep the public address | `curl -sI https://polcarboni.dev/music \| grep -i '^location'` | `location: /music/` (no `http://`, no `:8080`) |
| ❌ Framing refused | On another site, console: `document.body.innerHTML='<iframe src="https://polcarboni.dev"></iframe>'` | Empty frame, "refused … frame-ancestors" in the console |

✅ 2026-11-25: all pass.

**Rollback:** remove the header line(s) from the template and deploy again.
HSTS stays in visitors' browsers for up to a year (harmless: HTTPS only).

## 6. pol-tube list builder (ADR 0012)

The lab part of pol-tube: the job that builds the video list twice a day, and
the nginx locations that serve it. The page itself comes from the website repo.
Address: `https://polcarboni.dev/projects/youtube-tools/tube/` (since 2026-12-13; the old `/tube/` addresses redirect with `301`).

Status: applied 2026-11-26, checks 2026-11-27 (see below). Third play of `website.yml`
(tag `tube`); details in [services/tube](../../services/tube/README.md).

**Before:** keep an SSH session to the Pi open. Nothing changes in the
firewall or the tunnel; the risk is an nginx config that doesn't load
(the playbook runs `nginx -t` first and doesn't reload if it fails).

```bash
cd ~/home-lab/ansible
ansible-playbook website.yml --check --diff -K      # 1. dry run: read the diff
ansible-playbook website.yml --diff -K              # 2. apply (whole site: also the "Open pol-tube" button)
```

The first list is built right after the install (about 1–2 min, in the background).

| Test | Command / action | Expected |
|---|---|---|
| ✅ Timer | `systemctl list-timers tube-build` | Next run at 07:00 or 18:00 |
| ✅ First list built | `sudo journalctl -u tube-build -n 15` | One line per channel (`scanned …, kept …`), `Wrote /srv/tube/data/videos.json` |
| ✅ Page | `curl -s -o /dev/null -w '%{http_code}\n' https://polcarboni.dev/projects/youtube-tools/tube/` | `200` |
| ✅ List | `curl -s https://polcarboni.dev/projects/youtube-tools/tube/videos.json \| head -c 80` | `{ "generated": "…` |
| ✅ Old address | `curl -sI https://polcarboni.dev/tube \| grep -i '^location'` | `location: /projects/youtube-tools/tube/` |
| ✅ Headers on the page | `curl -sI https://polcarboni.dev/projects/youtube-tools/tube/ \| grep -ciE 'content-security\|permissions-policy\|strict-transport\|x-content-type\|referrer-policy'` | `5`, and the CSP line ends with `frame-src https://www.youtube-nocookie.com` |
| ✅ Browser | Open the page, Ctrl+F5 | A video plays, no CSP errors in the console |
| ✅ Rest of the site | `curl -sI https://polcarboni.dev/ \| grep -i content-security` | Same CSP as before (no `frame-src`) |
| ❌ Script, list folder not served | `curl -s -o /dev/null -w '%{http_code}\n' https://polcarboni.dev/projects/youtube-tools/tube/build_feed.py` (and `channels.yml`) | `404` |
| ❌ tube can't change the page | On the Pi: `sudo -u tube touch /srv/tube/public/x` | `Permission denied` |
| ❌ tube can't log in | `getent passwd tube` | shell `/usr/sbin/nologin` |

✅ 2026-11-27, all pass (browser check confirmed by the owner; addresses as they were then):
- Timer: next run `Fri 2026-11-27 07:03:55 CET` (07:00 + random delay); `LAST` empty because
  the first list was started by the playbook, not the timer.
- First list (2026-11-26 23:21, 12 s): 9 channels (e.g. `Easy German: scanned 200, kept 54`),
  `Wrote /srv/tube/data/videos.json`, `Deactivated successfully`. 1161 videos in the list.
- `/tube/` 200, `/tube` → `location: /tube/`, 5 headers with `frame-src https://www.youtube-nocookie.com`,
  site CSP without `frame-src`; `/tube/build_feed.py` and `/tube/channels.yml` 404.
- `sudo -u tube touch /srv/tube/public/x` → `Permission denied`; `tube` shell `/usr/sbin/nologin`.

Note: reading the job's log needs `sudo` (the admin user isn't in `adm` / `systemd-journal`).

**Rollback** (page offline, rest of the site unchanged):

```bash
# On the Pi
sudo systemctl disable --now tube-build.timer
# On the laptop: git revert the commit(s), or remove the tube locations
# from templates/nginx-website.conf.j2, then:
ansible-playbook website.yml --diff -K
```

Leftovers that do no harm and can be removed by hand: `/srv/tube`, the
`tube` user (`sudo userdel tube`), `/etc/systemd/system/tube-build.*`.

### 6.1 A date for every video (2026-12-13)

Before, only the 15 newest videos of a channel (the RSS feed) had a date. Now
`build_feed.py` adds yt-dlp's approximate date to all the others (details in
[services/tube](../../services/tube/README.md)). Old videos already in the list
get a date only from a full scan, so run one once after deploying the script.

```bash
cd ~/home-lab/ansible
ansible-playbook website.yml --check --diff -K --tags tube   # diff: build_feed.py only
ansible-playbook website.yml --diff -K --tags tube
# On the Pi: one full scan (about 1-3 min), as the tube user
sudo cp /srv/tube/data/videos.json /srv/tube/data/videos.json.bak            # rollback copy
sudo -u tube /srv/tube/venv/bin/python /srv/tube/build_feed.py /srv/tube/channels.yml \
  -o /srv/tube/data/videos.json --full
```

| Test | Command | Expected |
|---|---|---|
| ✅ Every video dated | `curl -sL https://polcarboni.dev/tube/videos.json \| grep -c '"published": ""'` | `0` |
| ✅ Approximate dates marked | `curl -sL https://polcarboni.dev/tube/videos.json \| grep -c '"approx": true'` | Thousands |
| ✅ Titles unchanged | Open a channel with `lang:` (e.g. tagesschau) | Titles still in German |

Laptop test (2026-12-13, `--full`, 19 channels, about 1 min): 12,795 videos, all with a date
(218 exact from RSS, 12,577 approximate); before, only the RSS ones had one. A first try without
the English listing left 8,558 videos of the 13 `lang:` channels undated.

✅ Pi, 2026-12-13 (list `generated` 21:29:38 UTC): 12,795 videos, `0` without a date, 12,574
approximate; tagesschau titles still German. Note: `curl` needs `-L`, because `/tube/` now
redirects (`301`) to the page's new address; without it, both counts are `0` (it counts the
redirect page, not the list).

**Rollback:** `git revert` the commit, deploy with `--tags tube`, then on the Pi
`sudo cp /srv/tube/data/videos.json.bak /srv/tube/data/videos.json`.

## 7. Deploy from the website repo (ADR 0015)

The website lives in its own private repo (`polcarboni/website`, working copy
`~/website`). `website.yml` never deploys the working copy: it fetches the
**last pushed** `main` (or `-e website_version=<tag or commit>`) with a
**read-only deploy key** into `~/.cache/home-lab/website-deploy`, builds it
there, checks it, and copies it. Settings: `ansible/group_vars/website.yml`.
The same key and settings are used by `lab-site.yml` (the lab site's look) and
`live-view.yml` (the lab pages, from `tools/lab/`).

### 7.1 One-time setup on the laptop

```bash
# 1. GitHub's host key: compare the printed fingerprint with the one GitHub
#    publishes (docs.github.com, "GitHub's SSH key fingerprints", ED25519:
#    SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU). Only if equal:
ssh-keyscan -t ed25519 github.com 2>/dev/null | tee /tmp/gh.key | ssh-keygen -lf -
cat /tmp/gh.key >> ~/.ssh/known_hosts && rm /tmp/gh.key

# 2. Deploy key: its own key pair, no passphrase (the playbook uses it unattended)
ssh-keygen -t ed25519 -f ~/.ssh/website-deploy -N "" -C "home-lab website deploy (read-only)"

# 3. Register it on the repo, read-only (gh's default: no --allow-write)
gh repo deploy-key add ~/.ssh/website-deploy.pub --repo polcarboni/website --title "home-lab deploy (read-only)"
```

The private key (`~/.ssh/website-deploy`) is never committed and never copied
to another machine; on a new laptop, make a new one and delete the old one on
GitHub (`gh repo deploy-key list` / `delete`).

> **Note:** the desktop's SSH agent (GNOME keyring, `gcr-ssh-agent`) loads every
> key in `~/.ssh` that has a `.pub` next to it, and `ssh-add -d` doesn't stick.
> Then a plain `ssh git@github.com` can log in as the deploy key
> (`Hi polcarboni/website!`) and other repos look missing over SSH. The
> playbook isn't affected (`IdentitiesOnly=yes`). Fix: keep the `.pub` out of
> `~/.ssh` after step 3 (`mv ~/.ssh/website-deploy.pub ~/backups/ssh-pub/`);
> it can be recreated with `ssh-keygen -y -f ~/.ssh/website-deploy`.

| Test | Command | Expected |
|---|---|---|
| ✅ Key can read | `GIT_SSH_COMMAND="ssh -i ~/.ssh/website-deploy -o IdentitiesOnly=yes" git ls-remote git@github.com:polcarboni/website.git main` | one line: `<commit>  refs/heads/main` |
| ❌ Key can't write | in a throwaway clone made with the key: `git push origin HEAD:refs/heads/deploy-key-test` | refused: `ERROR: The key you are authenticating with has been marked as read only.` |
| ❌ Key can't read other repos | same `ls-remote` with `git@github.com:polcarboni/home-lab.git` | refused: `Repository not found` |
| ✅ 2FA on | GitHub → Settings → Password and authentication | "Two-factor authentication: Enabled" |

### 7.2 Publishing

1. In `~/website`: edit, preview (`scripts/website-preview.sh`), commit, **push**.
2. In `~/home-lab/ansible`:
   ```bash
   ansible-playbook website.yml --check --diff -K   # read "Show what will go live" + any WARNING
   ansible-playbook website.yml --diff -K
   ```

What the dry run shows first:

| Task | Means |
|---|---|
| `Show what will go live` | the commit being deployed and the commits since the live one (stored on the Pi in `/var/lib/website/deployed`) |
| `Warn about unpushed work` (only if any) | uncommitted or unpushed changes in `~/website`: **not** in this deploy |
| `No symbolic links …` failed | a link in `_site/` or `tools/` (it could publish a laptop file): remove it in the repo, push, run again |
| `Stop if the deploy key is missing` | do 7.1 |

| Test | Command | Expected |
|---|---|---|
| ✅ Live version recorded | `ssh raspberrypi cat /var/lib/website/deployed` | the commit id shown by "Show what will go live" |
| ✅ Same as GitHub | `git -C ~/website rev-parse origin/main` | the same id (after `git fetch`) |
| ✅ Second run | run the playbook again | "same version as live", site tasks `ok` |
| ❌ Unpushed work stays local | commit something in `~/website` without pushing, dry run | WARNING "1 commit(s) … not pushed"; the change is not in the diff |
| ❌ Version file not public | `curl -s -o /dev/null -w '%{http_code}\n' https://polcarboni.dev/deployed` | `404` |

✅ 2026-12-01: key tests pass (read ok; other repo and push refused); dry run
with an unpushed commit warned and deployed `main` only; apply: `6bdd842`
recorded on the Pi, same as `origin/main`, `/deployed` gives `404`, second dry
run "same version as live". Symbolic link test (branch `link-test` with
`site/leak.txt -> ~/.bashrc`, `-e website_version=link-test`, dry run): the
link came through the fetch, the check failed with `_site/leak.txt`, the play
stopped before any copy task.

| Test | Command | Expected |
|---|---|---|
| ❌ Symbolic link refused | test branch with a link in `site/`, pushed; `ansible-playbook website.yml --check --diff -K -e website_version=<branch>`; then delete the branch (local + `git push origin --delete`) | "No symbolic links in what gets published" FAILED, lists the link; no copy task runs |

> **Note:** in a dry run, "Backend Python packages (pinned versions)" in the
> translate play shows `changed` and a simulated restart; the real run shows
> `ok`. Ansible's `pip` task can't tell in check mode; nothing changes.

### 7.3 Rollback

- **Content:** in `~/website`, `git revert <commit>` and push, then deploy;
  or deploy an earlier commit directly: `-e website_version=<commit>`.
- **This change (deploy from the repo):** `git revert` the ADR 0015 commits and
  the removal of `services/website/` (2026-12-01) in home-lab; the playbook
  then deploys `services/website/` from this repo again. The deploy key: `gh repo deploy-key delete <id> --repo polcarboni/website`.

