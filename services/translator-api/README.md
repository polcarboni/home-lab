# translator-api

Small HTTP service on the Jetson that lets the Pi's website use the video
translator (a separate project). Design: [ADR 0013](../../docs/adr/0013-translator-api.md).

**Status:** running on the Jetson since 2026-11-30, deployed with Ansible
(`ansible/translator-api.yml`). Deploy, checks, key changes, translator
updates and rollback: [runbook](../../docs/runbooks/translator-api.md).

All calls need `Authorization: Bearer <key>`, otherwise `401 not allowed`.

| Call | Answer |
|---|---|
| `GET /v1/health` | `{"status": "ok", "translator": {"version", "revision"}}` (from `TRANSLATOR_VERSION` / `_REVISION`) |
| `GET /v1/status` | running job (visitor, seconds, time to timeout) + waiting line in order |
| `POST /v1/jobs` `{"video_id": "<11 chars>", "target": "de", "client": "<visitor tag>"}` | `202 {"id": …, "status": "queued"}` |
| | `422` bad input · `409 already running` (this visitor's job is running) · `429 busy` (15 waiting) |
| `GET /v1/jobs/<id>` | `status`: queued / running / done / failed / cancelled; `position` when queued (1 = next); `error` when failed; `files` when done |
| `GET /v1/jobs/<id>/files/<name>` | the file (only names listed in `files`) |
| `DELETE /v1/jobs/<id>` | queued or running → `cancelled`; finished → files and job `deleted` |

Same visitor (`client`) asks again: a **queued** job is replaced, a **running**
one is kept and the new request gets `409`. Error codes: `timeout`,
`translator_error`, `start_error`, `no_output`, `internal_error`.

Every job runs with `--end 30 --fast-cut --single-audio --format mp4 --output-name video`:
the files are `video.mp4` and `video.<lang>.vtt`. Finished jobs not collected
(`DELETE`) are deleted after 1 h.

## Settings (environment)

| Variable | Meaning |
|---|---|
| `TRANSLATOR_API_KEY` | shared key, at least 32 characters; never in git |
| `TRANSLATOR_LANGUAGES` | allowed targets, e.g. `de,it` |
| `TRANSLATOR_CMD` | the translator program, e.g. `python -m app.main` |
| `TRANSLATOR_DATA_DIR` | data folder: `videos/` (translator), `jobs/` (results), `logs/` (private log) |
| `TRANSLATOR_MAX_WAITING` | jobs that may wait, default 15 |
| `TRANSLATOR_TIMEOUT_SECONDS` | default 900 (15 min); 300 on the Jetson (Ansible) |
| `TRANSLATOR_KEEP_SECONDS` | default 3600 (1 h) |

The service refuses to start if a required setting is missing.

## Develop on the laptop

```bash
cd services/translator-api
python3 -m venv ~/.venv/translator-api
source ~/.venv/translator-api/bin/activate
pip install -r requirements-dev.txt
pytest                                # automatic checks
```

Try it by hand with the fake translator (`tests/fake_translator.py`):

```bash
# terminal 1: new random key at every start, kept in /run/user/<uid>/tr-dev/
dev/serve.sh                          # or e.g. FAKE_MODE=hang dev/serve.sh

# terminal 2: adds key and address; "last" = id of the last job created
dev/call.sh POST /v1/jobs '{"video_id":"dQw4w9WgXcQ","target":"de","client":"anna"}'
dev/call.sh GET /v1/jobs/last
dev/call.sh GET /v1/jobs/last/files/video.mp4 -o video.mp4
dev/call.sh DELETE /v1/jobs/last
dev/call.sh GET /v1/health --nokey    # expect 401

# terminal 3: running job + waiting line, live
dev/watch.py

# several visitors (replace, 409, cancel, line full): 17 checks, OK / FAIL each
dev/scenario.py                       # --fast: shorter pauses
```

Fake translator settings: `FAKE_MODE` (`ok`, `fail`, `hang`), `FAKE_SECONDS`
(default 30 in `serve.sh`).
