# translate-web: the translate backend (Pi)

The public backend behind the translator page on `polcarboni.dev`
([ADR 0014](../../docs/adr/0014-public-translate-page.md)). It takes a YouTube
link, has the first 30 s dubbed by the translator API on the Jetson
([translator-api](../translator-api/README.md)), and hands the result back. It
is the only caller of the Jetson; the page never talks to the Jetson. The page
itself lives in the private website repo.

Deploy, checks, off switch and rollback: [runbook](../../docs/runbooks/translate-page.md).

## API (`/translate/api/`, on `127.0.0.1:8095`, behind nginx)

| Method and path | What |
|---|---|
| `POST /jobs` `{"url", "target"}` | Start a job (one active job per visitor) |
| `GET /jobs/<id>` | Status: place in the line, seconds, error, result |
| `DELETE /jobs/<id>` | Cancel it, or delete its result |
| `GET /jobs/<id>/files/<name>` | The video or subtitles (owner only); `?download=1`, `&subtitles=1` |
| `GET /video?url=<link>` | Title and channel, for the preview card |
| `GET /languages` | The target languages offered now |
| `GET /status` | `{"online": true/false, "version", "commit"}`: does the Jetson answer (checked at most every 10 s), which translator release |

Each browser gets a random visitor cookie; a visitor only sees their own jobs.
Errors are short codes; the page turns them into text.

## Settings (environment, set by Ansible in the service)

| Variable | Meaning |
|---|---|
| `TRANSLATE_LANGUAGES` | Offered target languages, e.g. `de,it` (as allowed on the Jetson) |
| `TRANSLATE_MAX_WAITING` | Jobs that may wait, default `15` |
| `TRANSLATE_KEEP_SECONDS` | How long a finished video is kept, default `1800` |
| `TRANSLATE_RESULTS_DIR` | Where finished videos are kept (emptied at start) |
| `TRANSLATE_JETSON_URL` | The Jetson API, from `/etc/translator-api/url` |
| `TRANSLATE_JETSON_KEY_FILE` | File with the API key, `/etc/translator-api/key` |

## Code

| File | What |
|---|---|
| `app/main.py` | The FastAPI app and the endpoints above |
| `app/line.py` | The waiting line (in memory: a restart loses waiting jobs) |
| `app/jetson.py` | Client for the Jetson API |
| `app/results.py` | Finished videos and their files (subtitles packed in on request); the line decides when they go |
| `app/youtube.py`, `app/links.py` | Title lookup, link checks |
| `dev/serve.sh` | Run it by hand on the Pi with the real Jetson |

## Tests (laptop, no Jetson needed: fakes in `tests/`)

```bash
python3 -m venv ~/.venv/translate-web
~/.venv/translate-web/bin/pip install -r requirements-dev.txt
~/.venv/translate-web/bin/python -m pytest
```
