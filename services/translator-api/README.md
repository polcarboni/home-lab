# translator-api

Small HTTP service on the Jetson that lets the Pi's website use the video
translator (a separate project). Design: [ADR 0013](../../docs/adr/0013-translator-api.md).

**Status:** step 2 of the build: health check + API key only. No translation yet.

| Call | Answer |
|---|---|
| `GET /v1/health` with `Authorization: Bearer <key>` | `{"status": "ok"}` |
| Any call without the right key | `401 not allowed` |

The key comes from the environment variable `TRANSLATOR_API_KEY` (at least 32
characters). Without it the service refuses to start. The key is never in git.

## Develop on the laptop

```bash
cd services/translator-api
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest                      # automatic checks
```

Run it by hand:

```bash
export TRANSLATOR_API_KEY="$(openssl rand -hex 32)"
.venv/bin/uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000
```
