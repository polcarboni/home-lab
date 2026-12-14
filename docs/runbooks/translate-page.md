# Runbook: translate backend (`translate-web`)

Goal: the public backend behind the translator page: it takes a YouTube link,
has the first 30 s dubbed on the Jetson, and hands the result back
([ADR 0014](../adr/0014-public-translate-page.md)). Public, no login, in use.
The page itself comes from the website repo and is served at
`https://polcarboni.dev/projects/youtube-tools/translator/` (since 2026-12-13;
`/translate/` redirects). The API stays at `/translate/api/`.

Status: deployed 2026-11-30.

## 1. How it works

```
Visitor ──▶ Cloudflare ──tunnel──▶ nginx (Pi)
                                     /projects/youtube-tools/translator/ → /srv/translate/public (page)
                                     /translate/api/  → translate-web 127.0.0.1:8095 (Pi)
                                                          │ key, one job at a time
                                                          ▼
                                                   Jetson API :8000 (runbook translator-api.md)
```

| Part | Where (Pi) |
|---|---|
| Page | `/srv/translate/public/` (from the website repo, `tools/translate/`) |
| Backend | service `translate-web`, user `translate-web` (group `translator-client`: reads `/etc/translator-api/key`), code in `/opt/translate-web/` |
| Results | `/var/lib/translate-web/results/` (`0700`): deleted after 30 min, on the visitor's next request, or at a restart |
| Limits (nginx, per visitor address) | 6 new jobs a minute, 30 title lookups a minute; answer `{"detail":"busy"}` |
| Limits (backend) | one active job per visitor (cookie), 15 waiting, 30 s per video, 5 min per job (Jetson) |

All `ansible-playbook` commands run on the **laptop**, from `~/home-lab/ansible`.

## 2. Deploy or update

```bash
ansible-playbook website.yml --tags translate --check --diff -K
ansible-playbook website.yml --tags translate --diff -K
```

`--tags translate` touches only the nginx config and this page. nginx is
checked (`nginx -t`) before it is reloaded. A first dry run shows some
`...ignoring` errors (user and files don't exist yet): expected.

When `translate.css` or `translate.js` change, raise their `?v=N` in
`index.html` (Cloudflare caches them).

## 3. Off switch (when not testing)

The real off switch is the **backend**: then no code runs for visitors. The
page still loads and says "not reachable".

| | Command (laptop) |
|---|---|
| Off | `ansible-playbook website.yml --tags translate -K -e translate_enabled=false` |
| On | `ansible-playbook website.yml --tags translate -K -e translate_enabled=true` |

Quick, by hand on the Pi: `sudo systemctl disable --now translate-web` (off),
`sudo systemctl enable --now translate-web` (on). A later playbook run without
`-e translate_enabled=false` turns it back **on**.

Turning off the Jetson alone stops the translations, but the backend still
answers (title lookups, jobs that fail after ~60 s).
`GET /translate/api/status` tells whether the Jetson is up: the backend asks
the Jetson's `/v1/health` (gives up after 2 s) and answers `{"online": true}`
or `{"online": false}`. The answer is reused for 10 s, so many visitors cause
one check, not one each.

## 4. Checks

| Test | Where | Command | Expected |
|---|---|---|---|
| Service | Pi | `systemctl status translate-web --no-pager \| head -3` | `active (running)` (or `inactive` when off) |
| Backend | Pi | `curl -s http://127.0.0.1:8095/translate/api/languages` | `{"languages":["de","it"]}` |
| Jetson on | Pi | `curl -s http://127.0.0.1:8095/translate/api/status` | `{"online":true,"version":"v0.1.0","commit":"cc8828b"}` |
| Jetson off | Pi | same, 10 s or more after the last check | `{"online":false,"version":null,"commit":null}` (after ~2 s) |
| Not reachable from outside directly | Pi | `ss -ltn 'sport = :8095'` | only `127.0.0.1:8095` |
| Page | phone, mobile data | `https://polcarboni.dev/projects/youtube-tools/translator/` | thumbnail + title after pasting a link |
| Job limit | laptop | 8 quick `curl -s -X POST -H 'Content-Type: application/json' -d '{"url":"jNQXAC9IVRw","target":"de"}' https://polcarboni.dev/translate/api/jobs` | after a few: `{"detail":"busy"}` (or `already_running`) |
| Off switch | phone | page after "Off" | loads; Translate says "not reachable" |

## 5. Logs

| What | Command (Pi) |
|---|---|
| Backend (job steps: sent / done / errors; no visitor data, no request lines) | `sudo journalctl -u translate-web -n 50` |
| Visitors (nginx, IP addresses, stays on the Pi) | `sudo tail /var/log/nginx/access.log` |
| The translator itself | Jetson: `sudo tail /var/lib/translator-api/logs/translator-api.log` |

## 6. Languages

Three settings must agree, and each language needs a Piper voice on the Jetson:

1. Jetson: voice downloaded with the owner's translator (the API's models are
   read-only and offline): `docker compose run --rm --entrypoint python translator -c "from app.stages.synthesize import download_voice; download_voice('es')"`
   in `~/youtube-translator`.
2. `translator_api_languages` (`translator-api.yml`), then that playbook.
3. `translate_languages` (`website.yml`), then `--tags translate`.

The page shows languages the backend doesn't offer as "(soon)".

## 7. Roll back / remove

```bash
# Pi
sudo systemctl disable --now translate-web
sudo rm -rf /opt/translate-web /srv/translate /var/lib/translate-web /etc/systemd/system/translate-web.service
sudo userdel translate-web
```

Then remove the `/translate` locations and the two `limit_req_zone` lines from
`ansible/templates/nginx-website.conf.j2` and the translate play from
`website.yml`, and run `website.yml` (nginx is reloaded with the old config).

## 8. Open points (before advertising the page)

- 📝 **SQLite** for the waiting line (a restart loses waiting jobs today).
- 📝 **Bot check** (Turnstile) or Cloudflare Access; rights notice; request log.
- 📝 **Package updates:** FastAPI, uvicorn and httpx are pinned in
  `services/translate-web/requirements.txt`; automatic Debian updates don't
  cover them. Check and raise the pins now and then, then run the playbook.
