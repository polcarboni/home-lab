# Plan: focused YouTube feed on the Raspberry Pi

_Status: idea / planning (2026-11-19, updated 2026-11-25). A prototype script
exists outside the repo; nothing is deployed. Section 0 overrides the older
sections where they disagree._

A small web page, hosted on the Pi, that shows **only new videos from channels I
chose**. No home feed, no recommendations, no Shorts, no endless scroll. I still
watch the content I like, without the parts of YouTube designed to keep me there.

---

## 0. Update 2026-11-25: current direction

| Topic | Now | Was |
|---|---|---|
| Where it lives | **First a page** `polcarboni.dev/tube/`, **later** the subdomain `tube.polcarboni.dev` | Subdomain from the start |
| Web server | **nginx** (same as the website, [ADR 0011](../adr/0011-public-website-cloudflare-tunnel.md)), same Cloudflare Tunnel | Caddy |
| Video source | **No API key:** `yt-dlp` *lists* a channel's uploads playlist (flat mode: id, title, duration; nothing downloaded) + RSS feed for the dates | RSS only (section 3, option A) |
| Shorts | Dropped by duration (e.g. under 5 min) | `/shorts/` redirect check |
| List | **Fixed number of videos, no endless scroll** (the prototype still loads more on scroll: to remove) | Same goal |
| Refresh (decided 2026-11-26) | **Twice a day, automatic, at 07:00 and 18:00** (systemd timer, `Persistent=true` so a missed run catches up, small random delay): update `yt-dlp` in its venv (`pip install --upgrade`), then rebuild `videos.json`. Exception to [ADR 0010](../adr/0010-automatic-updates.md) "outside sources by hand": an old `yt-dlp` stops working when YouTube changes. A failed channel keeps its last good videos; if all fail, the file stays unchanged (exit 1, visible in the timer's status) | Every 3 h, yt-dlp not covered |

**Rules so the later move to the subdomain is only a config change:**
1. Generated files live **outside** the website's `site/` folder (e.g.
   `/srv/tube/public`), served at `/tube/` by an nginx `location`: Ansible
   manages `site/` and would overwrite them.
2. **Relative links only** inside the tube page (`style.css`, not `/tube/style.css`).
3. Back link as a full address: `https://polcarboni.dev/`.
4. On the move: `polcarboni.dev/tube/…` → `301` to `https://tube.polcarboni.dev/…`.

**Known risks:**
- `yt-dlp` is still automated access to YouTube (against its terms; YouTube
  may block the home IP with "confirm you're not a bot"). Refresh rarely (3–6 h,
  few channels); fall back to RSS only if blocked.
- `yt-dlp` comes from `pip`: **not** covered by the nightly updates
  ([ADR 0010](../adr/0010-automatic-updates.md)), needs its own update step.
- The prototype sandboxes the player to disable "Watch on YouTube": YouTube's
  embed rules discourage changing the player, and some videos may not play.
  Test with several channels.
- As a page it's **public as soon as it's deployed**: develop and preview on
  the laptop first. Browser data (e.g. "watched" marks) is tied to the
  address and would be lost in the move: add such marks after it.

**Next:** move the script to `services/tube/` (with `channels.example.yml`),
fixed list, laptop preview; then an ADR (public or not, page first then
subdomain) before the first deploy; then the Pi setup with Ansible (user,
timer, nginx `location`).

---

## 1. The idea in two sentences

A scheduled job on the Pi checks a fixed list of channels a few times a day and
builds a plain page of their latest videos. Clicking a video opens a player
page with nothing else on it; when the video ends I get a "back to list"
button, not suggestions.

---

## 2. What YouTube does vs what this page does

| Distraction on YouTube | On this page |
|---|---|
| Home feed with recommended videos | Only channels from my list (`channels.yml`) |
| Related videos beside the player | Player alone on the page |
| Autoplay of the next video | Off: nothing plays until I click |
| Suggestions at the end of a video | Player hidden when the video ends, replaced by "back to list" |
| Infinite scroll | One fixed list (e.g. last 7 days, max 30 videos), then it stops |
| Shorts | Filtered out |
| Search box | None: adding a channel means editing the list (a deliberate step) |
| Comments, likes, notifications | None |

Optional extras: mark videos as watched, hide videos older than N days, a
"today you watched X min" counter.

---

## 3. How to get the videos (options)

| Option | How it works | Pros | Cons |
|---|---|---|---|
| **A. Channel RSS feed** (recommended to start) | Every channel has a public feed: `https://www.youtube.com/feeds/videos.xml?channel_id=UC...` with its latest ~15 videos | No account, no API key, tiny load, easy to code | Only the last 15 uploads; no duration, so Shorts need an extra check |
| B. YouTube Data API v3 | Ask Google's API for a channel's uploads | Has duration and more metadata | Needs a Google API key and a daily quota (plenty for a few channels) |
| C. Download with `yt-dlp` (e.g. Pinchflat, ytdl-sub) | Download new videos of the chosen channels and play them from my own server | No YouTube player at all, works offline, zero suggestions | Needs disk (a USB SSD, not the SD card); downloading is against YouTube's terms; more to maintain |
| D. Alternative front-end (Invidious, Piped) | A full YouTube replacement site, self-hosted | Subscriptions without a Google account | Heavy; often breaks when YouTube changes; it still has search and trending, so the "no discovery" goal leaks |

**Direction:** start with **A** (RSS) + the embedded player from
`youtube-nocookie.com`. If the embedded player still feels too "YouTube",
move the channels I watch most to **C** later.

### Filtering Shorts with RSS
The feed doesn't say whether a video is a Short. Two cheap checks:
- request `https://www.youtube.com/shorts/<id>`: a normal video redirects to
  `/watch`, a Short doesn't;
- or use option B only for the duration.

### Stopping end-of-video suggestions
The embedded player shows suggestions when a video ends. The page uses the
YouTube IFrame Player API: when the player reports **"ended"**, the page
removes the player and shows "back to list". Parameters `rel=0` and
`autoplay=0` reduce the rest.

---

## 4. Architecture

```
Browser (laptop / phone, Tailscale on)
   │  HTTPS :443
   ▼
Raspberry Pi
   ├─ Caddy (reverse proxy, the same one as the gateway plan)
   │     └─ tube.lab  →  serves /srv/tube/public (plain files)
   └─ systemd timer, every 3 h
         └─ build-feed script: read channels.yml → fetch RSS → filter Shorts
            → write index.html + watch pages to /srv/tube/public
```

Why a **static page** (files built by a script) instead of a running web app:

| | Static page | Running app (e.g. Flask) |
|---|---|---|
| Uses RAM/CPU when idle | ~0 | a process always running |
| What can break | the build job; the page stays as last built | the app, its port, its dependencies |
| Watched-video marks | in the browser (`localStorage`) | in a database, synced across devices |

Start static. If I want "watched" synced between phone and laptop, add a tiny
API (one endpoint + SQLite) later.

### Files

| Path | What |
|---|---|
| `services/tube/channels.example.yml` | Format of the channel list (in the repo) |
| `/srv/tube/channels.yml` | My real list (on the Pi; can stay out of the repo if I prefer) |
| `services/tube/build_feed.py` | The build script |
| `services/tube/templates/` | HTML templates |
| `/srv/tube/public/` | Generated site, served by Caddy |
| `tube-build.service` + `.timer` | Runs the script every 3 h |

---

## 5. Can the Pi serve this page next to other pages? Yes

The Pi can host many sites on the **same port 443**. The reverse proxy
(Caddy) looks at **which name the browser asked for** and sends the request to
the right place. This is called *name-based virtual hosting*.

```
https://tube.lab       ─┐                  ┌─▶ files in /srv/tube/public
https://status.lab     ─┼─▶ Pi :443 Caddy ─┼─▶ Grafana / status app on the Pi
https://translate.lab  ─┘                  └─▶ translation web app → Jetson
```

How it works, step by step:
1. The DNS on the Pi (gateway plan, step 3) points all three names to the Pi.
2. The browser connects to the Pi on 443 and says which name it wants
   (in the TLS handshake and in the HTTP `Host` header).
3. Caddy picks the matching block in its config and serves that site.

Example Caddy config (sketch):

```caddyfile
tube.lab {
    root * /srv/tube/public
    file_server
}

status.lab {
    reverse_proxy 127.0.0.1:3000
}

translate.lab {
    reverse_proxy 127.0.0.1:8080
}
```

Other ways, and why not:

| Way | Example | Verdict |
|---|---|---|
| **One name per site** (recommended) | `tube.lab`, `status.lab` | Clean; each app thinks it lives at `/` |
| One name, different paths | `lab/tube/`, `lab/status/` | Fewer DNS names, but every app must support living under a sub-path (many don't) |
| One port per site | `pi:8081`, `pi:8082` | Works, but more ports to open, remember and firewall |

**Load on the Pi:** a static page costs almost nothing. The real limits on
the Pi are RAM-heavy services (Grafana/Prometheus, a database), not the number
of sites.

### Important: who may open `tube.lab`?
The gateway plan lets other tailnet users reach Pi `:443`. Tailscale ACLs work
on **IP + port**, not on names, so if someone can open `translate.lab` they
can also reach `tube.lab`. This page is personal, so the restriction must happen
in Caddy or the app:

| Option | How | Notes |
|---|---|---|
| **Caddy allows only my devices** (simple) | `remote_ip` matcher with my devices' Tailscale IPs (`100.64.0.x`); others get 403 | Edit the list when I add a device |
| Tailscale identity | Caddy plugin / `tailscale serve` passes the logged-in Tailscale user; allow only me | Nicer, a bit more setup |
| Separate port only for me | e.g. `:8443`, ACL allows only me | Simple, but goes against "only 443" |

---

## 6. Public access from the internet (people without the VPN)

Goal: anyone can open the page from a normal browser, served
**from the Pi**, at a **name that never changes**, which **doesn't reveal the
tailnet name** or the home IP, and with **no port open on the router**
(ADR 0001 stays true for the home network).

### Options compared

| Option | Cost | Fixed name | Hides tailnet name and home IP | Verdict |
|---|---|---|---|---|
| **Own domain + Cloudflare Tunnel** | ~$10–12/year | ✅ e.g. `tube.polcarboni.dev` | ✅ | **Chosen** |
| Free `eu.org` domain + Cloudflare Tunnel | Free | ✅ e.g. `tube.mylab.eu.org` | ✅ | Free alternative: same setup, but manual approval (days to weeks) and a less clean name |
| Tailscale Funnel | Free | ✅ | ❌ URL is `<machine>.tailXXXXXX.ts.net` | Rejected: exposes the tailnet name |
| Cloudflare quick tunnel (`trycloudflare.com`) | Free, no account | ❌ random name every restart | ✅ | Only for quick tests |
| ngrok free plan | Free | ✅ one fixed `ngrok-free` domain | ✅ | Rejected: shows visitors a warning page first; 1 GB/month |
| Router port forward | Free | needs dynamic DNS | ❌ exposes home IP | Rejected: breaks ADR 0001 |

### Chosen: own domain + Cloudflare Tunnel

Two pieces:

1. **A domain** bought at **Cloudflare Registrar**: one name for the whole
   lab (e.g. `polcarboni.dev`), with free subdomains per service
   (`tube.`, later `status.`, `translate.`). It matches my GitHub name, so the
   repo and the live services share one identity.
2. **Cloudflare free plan**: manages the domain's DNS and runs the **tunnel**.
   A small program on the Pi (`cloudflared`) opens an **outbound** connection
   to Cloudflare. Visitors connect to Cloudflare, and Cloudflare passes the
   requests down that connection to the Pi.

```
Visitor's browser ──HTTPS──▶ Cloudflare (tube.polcarboni.dev) ──tunnel (opened by the Pi)──▶ Pi: cloudflared
                                                                                               └─▶ 127.0.0.1:8081 Caddy, public site only
                                                                                                     └─▶ /srv/tube/public
```

| Question | Answer |
|---|---|
| Cost | Domain ~$10–12/year; tunnel, DNS and certificate free |
| Public address | `https://tube.polcarboni.dev` (example): fixed, I choose it |
| What visitors can learn | Only Cloudflare's addresses. No home IP, no tailnet name, no machine names |
| HTTPS certificate | Automatic, managed by Cloudflare |
| Ports opened on the router | None |
| Who can reach what | Only what the tunnel config lists: one local port, nothing else in the lab |
| Extras for the portfolio | Cache, rate limits, web firewall, visitor stats, access rules |

### The domain: choosing and buying

**Finding a free name:** `scripts/check-domain.sh` asks the official registries
(RDAP) whether a name is registered:

```bash
scripts/check-domain.sh polcarboni pol-tube          # checks .com .net .dev
```

Result on 2026-11-19: `polcarboni.com`, `.net` and `.dev` were all free.
"Available" in the script isn't a guarantee (reserved or premium names exist):
the Cloudflare search shows the real availability and price.

**Choosing the ending:**

| Ending | Approx. price/year at Cloudflare | Notes |
|---|---|---|
| `.com` | ~$10–11 | The default everyone recognises |
| `.dev` | ~$12 | Fits a developer portfolio; browsers force HTTPS for it (fine: Cloudflare provides HTTPS) |
| `.net` | ~$10–12 | Fallback |
| `.xyz`, `.online`… | $1–2 first year elsewhere, then $10–40 | Avoid: cheap promo, expensive renewals |

Why Cloudflare as the registrar: it sells at the registry price (+ $0.20
fee), renewal costs the same as the first year, the owner details are hidden
in the public records for free, and the DNS is already where the tunnel needs it.

**A domain is rented, not owned:** it's paid per year; as long as it's
renewed, nobody else can take it.

**Buying, step by step (~10 minutes):**

| # | Action | Why |
|---|---|---|
| 1 | Create a Cloudflare account and **turn on two-factor login** | Whoever controls the account controls the domain and the site |
| 2 | Add a payment method (card or PayPal) under **Billing** | Needed before buying |
| 3 | **Domain Registration → Register Domains**, search the name | Shows real availability and exact price |
| 4 | Choose 1 year | Renewals cost the same, no need to prepay |
| 5 | Enter real contact details (name, address, email, phone) | The domain rules require them; Cloudflare hides them from the public owner records |
| 6 | Leave **auto-renew** on and pay | Tax may be added depending on the country |
| 7 | **Click the verification link in the email** that follows | ⚠️ Without it the domain is suspended after ~15 days |

**Right after buying:**
- The domain is in the Cloudflare account with DNS already on Cloudflare:
  there are no nameservers to change.
- Nothing is online yet. A domain without records just doesn't resolve.
- For 60 days it can't be moved to another registrar (a normal rule, not a problem here).

**Every year:**
- Auto-renew charges the card about a month before expiry; Cloudflare emails first.
- Keep the payment method valid. After expiry there's a short grace period,
  and then anyone can register the name.

### The public door on the Pi

**Why the tunnel points to a separate local port (`8081`) and not to `:443`:**
Caddy has a block listening on `127.0.0.1:8081` that contains **only** the tube
site. Even if someone tries other names, nothing else is reachable through
that door. Private sites stay on `:443`, reachable only from the tailnet.

```caddyfile
# Public door: reachable only via the Cloudflare tunnel, serves only the tube page
http://127.0.0.1:8081 {
    root * /srv/tube/public
    file_server
    header {
        X-Content-Type-Options nosniff
        Referrer-Policy no-referrer
        Content-Security-Policy "default-src 'self'; frame-src https://www.youtube-nocookie.com; img-src 'self' https://i.ytimg.com; script-src 'self' https://www.youtube.com"
    }
}
```

Tunnel setup on the Pi (sketch):

```bash
cloudflared tunnel login                          # opens a browser link to authorise the domain
cloudflared tunnel create tube                    # creates the tunnel + a credentials file (secret: never commit)
cloudflared tunnel route dns tube tube.polcarboni.dev
```

```yaml
# /etc/cloudflared/config.yml
tunnel: <TUNNEL-ID>
credentials-file: /etc/cloudflared/<TUNNEL-ID>.json
ingress:
  - hostname: tube.polcarboni.dev
    service: http://127.0.0.1:8081
  - service: http_status:404          # anything else: refused
```

```bash
sudo cloudflared service install      # runs as a systemd service
sudo systemctl stop cloudflared       # rollback: site offline instantly
```

### Before the domain is set up
Test the whole chain with a **quick tunnel**:
`cloudflared tunnel --url http://127.0.0.1:8081`. It prints a random
`https://<words>.trycloudflare.com` address. It works without an account,
and the name changes every time it restarts, so it's only for testing.

### Changing the name later is easy (Cloudflare)
Because the domain's DNS and the tunnel are both in Cloudflare, the public name
is just a setting:

| Change | What to do | Site/Caddy changes? |
|---|---|---|
| Different sub-name (`videos.polcarboni.dev`) | Add a new `hostname` line in `config.yml` + `cloudflared tunnel route dns`; remove the old one | No |
| Another domain (bought or free `eu.org`) | Add the domain to Cloudflare, then the same two steps | No |
| Add another public site later | One more `hostname` → its own local port | No change to existing sites |

The tunnel always points to the same local door (`127.0.0.1:8081`), so the
site never needs to know its public name.

### Rules for the public version
- **Static files only**: no login, no database, no code that runs for visitors.
- **No downloads (option C) in public**: that would redistribute other people's videos.
- Private extras (watched sync, watch-time counter) stay on `tube.lab` (tailnet only).
- Cloudflare decrypts the traffic at its edge: fine for a public static page,
  but don't put private services behind this tunnel.
- Publishing anything is a change to ADR 0001's "nothing exposed" rule →
  write an ADR (*"Publish selected static sites via an outbound Cloudflare Tunnel"*)
  before going live.

---

## 7. Implementation order

Each step: ADR if a choice is made, runbook, portfolio write-up with real
output; Ansible for the Pi setup where possible.

### Step 0: Before starting
- [ ] Write the channel list (5–15 channels) and find each `channel_id`.
- [ ] Open one channel's RSS URL in the browser to see the format.
- [ ] Decide: wait for the Caddy/DNS steps of the gateway plan, or start with a
      temporary setup (below).

**Temporary setup (no gateway yet):** `python3 -m http.server` on the Pi bound
to its Tailscale IP, or `tailscale serve` for quick HTTPS on the Pi's
MagicDNS name. Move behind Caddy once it exists.

### Step 1: Build script (on the laptop first)
- [ ] `build_feed.py`: read `channels.yml`, fetch RSS, merge, sort by date,
      keep last 7 days / max 30.
- [ ] Shorts filter (the `/shorts/` redirect check), cache results so each
      video is checked only once.
- [ ] Generate `index.html` (thumbnail, title, channel, date) and one watch page per video.
- [ ] Watch page: nocookie embed, `rel=0`, no autoplay, hide player on "ended".
- [ ] Works on a phone screen.

### Step 2: Run it on the Pi
- [ ] Dedicated system user (`tube`), no login shell; output in `/srv/tube/public`.
- [ ] systemd service + timer (every 3 h); logs in `sudo journalctl -u tube-build`.
- [ ] Ansible role to install it all.
- [ ] Verify: timer listed in `systemctl list-timers`, page rebuilds, a new upload appears.

### Step 3: Serve it through Caddy
- [ ] Add `tube.lab` to DNS and to the Caddyfile; validate with `caddy validate`.
- [ ] Restrict to my devices (Section 5).
- [ ] Positive test: my phone and laptop open it. Negative test: another
      tailnet device gets 403.

### Step 4: Make it public with Cloudflare Tunnel
- [ ] Write the ADR (Section 6) and get it accepted.
- [ ] Choose the name and ending (`scripts/check-domain.sh`, then the Cloudflare search).
- [ ] Buy it at Cloudflare Registrar (Section 6 steps): two-factor login on,
      auto-renew on, **email verification link clicked**, owner details hidden.
- [ ] Caddy `127.0.0.1:8081` public block with security headers
      (`caddy validate`); test the chain with a `trycloudflare.com` quick tunnel.
- [ ] Create the named tunnel, `config.yml` with one hostname + 404 catch-all;
      install as a systemd service (via Ansible; credentials file kept out of the repo).
- [ ] Positive test: open the URL from a phone on mobile data **with Tailscale off**.
- [ ] Negative tests: other names/paths return 404; `translate.lab` / `status.lab`
      are not reachable; `nmap` of the home public IP shows no open ports;
      `dig` of the public name returns only Cloudflare addresses.
- [ ] Check headers (`curl -I`, securityheaders.com) for the portfolio write-up.
- [ ] Rollback written and tested: `sudo systemctl stop cloudflared`.

### Step 5: Optional
- [ ] "Watched" marks (browser storage first, synced API later).
- [ ] Daily watch-time counter.
- [ ] Option C (downloads) for favourite channels, on a USB SSD.
- [ ] Block `youtube.com` on my own devices via the Pi DNS at certain hours,
      so the page becomes the only way in. (Embeds need some YouTube domains, so test which ones.)

---

## 8. Open decisions

| Decision | Options | Notes |
|---|---|---|
| Video source | ~~RSS (start) / API / downloads~~ **yt-dlp listing + RSS dates** (2026-11-25) | Sections 0, 3 |
| Page type | Static (start) / small app | Section 4 |
| Public or only for me | Public page / Cloudflare Access login / tailnet only | Open (2026-11-25); decide in the ADR |
| Channel list public? | Commit `channels.yml` / keep only an example | It reveals personal interests |
| Refresh interval | e.g. every 3 h | Less often = less temptation to check |
| Public access | Own domain + Cloudflare Tunnel (chosen) / free EU.org domain + tunnel | Section 6; Funnel rejected (exposes the tailnet name) |
| Domain name | `polcarboni.com` / `polcarboni.dev` (both free on 2026-11-19) | One domain for the whole lab; easy to change in Cloudflare |

---

## 9. Public-repo reminder

Don't commit Tailscale IPs used in the Caddy allow-list (use `100.64.0.x`),
nor build logs that include real IPs. Decide whether the real channel list is
fine to publish. Never commit the tunnel credentials file
(`/etc/cloudflared/<TUNNEL-ID>.json`) or the Cloudflare login certificate
(`~/.cloudflared/cert.pem`); truncate the tunnel ID in docs.
