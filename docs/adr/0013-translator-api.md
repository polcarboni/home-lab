# ADR 0013: Translator API on the Jetson

- **Status:** Proposed
- **Date:** 2026-11-27

## Context

The website on the Pi will show a translated 30 s preview of a YouTube video.
The translator is a **separate project** (Docker image `youtube-translator:stable`,
a command-line program). It needs the GPU and ~4 GB RAM per job, and its logs
contain the home's public IP.

Requirements (owner, 2026-11-27):

- Visitors never talk to the Jetson. Path: browser → Pi backend → Tailscale → Jetson.
- The translator project is not changed; home-lab only adds a small service around it.
- Low memory when idle; one job at a time.
- Network checked 2026-11-27: Pi → Jetson `:8000` over Tailscale works,
  laptop → Jetson `:8000` over home Wi-Fi times out.

## Decision

```
Pi backend ──Tailscale :8000 + API key──▶ translator-api (always on, small)
                                              │ one job at a time
                                              ▼
                                python -m app.main ... (per job, then exits)
```

| Topic | Choice |
|---|---|
| Code | `services/translator-api/` in home-lab, Python + **FastAPI** |
| Image | `FROM youtube-translator:stable` + the API; same volumes, env file and `runtime: nvidia` as the translator |
| Jobs | The CLI runs as a **subprocess** per job (models load per job, nothing big in memory when idle). No Docker socket |
| Queue | One job runs, a few wait; more → "busy". Kept in memory: a restart loses the queue |
| Input | Only a **YouTube video ID** (11 characters) + a target language from an allowed list. The API builds the URL; the arguments go as a list, never through a shell |
| Fixed limits | Always `--end 30 --fast-cut --single-audio --format mp4` |
| Output | Only status (queued / running / done / failed) + a short error code. **Never logs**. Files: only those listed in `job.json` → `outputs` |
| Login | API key in the `Authorization` header; key in Ansible Vault → env file on the Jetson, never in git |
| Network | `network_mode: host`, listens on the Jetson's Tailscale IP `:8000` only. The Tailscale policy (only `tag:gateway`) and the host firewall (ADR 0005) both apply |
| Cleanup | Jobs older than a few hours are deleted |
| Deploy | Ansible updates only this service, never the translator |
| Pi side | Jetson not reachable → the website shows "Error: not available" |

## Alternatives considered

| Option | Why not |
|---|---|
| API inside the translator image, models always loaded (earlier plan) | Faster jobs, but ~4 GB used all the time; changes the translator project |
| API starts a new container per job (Docker socket) | Docker socket = root on the Jetson |
| Accept any video URL | The Jetson could be made to download from any site; YouTube only is enough for a showcase. Other sites can be added in the API later; the translator already supports them |
| Published Docker port (`ports:`) | Skips the host firewall (ADR 0007) |

## Consequences

- Each job loads the models again: slower start (time measured later).
- A Jetson restart loses waiting jobs; the visitor tries again.
- `docs/plans/public-translation-preview.md` Step 2 is replaced by this ADR.
