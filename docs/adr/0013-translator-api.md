# ADR 0013: Translator API on the Jetson

- **Status:** Accepted (2026-11-30)
- **Date:** 2026-11-27

## Context

The website on the Pi will show a translated 30 s preview of a YouTube video.
The translator is a **separate project**
([youtube-translator](https://github.com/polcarboni/youtube-translator); Docker image
`youtube-translator:stable`, a command-line program). It needs the GPU and ~4 GB RAM per job, and its logs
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
| Queue | One job runs, up to **15 wait**; more → `429 busy`. Kept in memory: a restart loses the queue. A job can be cancelled (`DELETE`). **One active job per visitor** (`client` tag from the Pi): a waiting one is replaced in place, a running one blocks a new request (`409`) |
| Input | Only a **YouTube video ID** (11 characters), a target language from an allowed list, and a random visitor tag (never a name or IP). The API builds the URL; the arguments go as a list, never through a shell |
| Fixed limits | Always `--end 30 --fast-cut --single-audio --format mp4 --output-name video`; a job is stopped after **5 min** |
| Output | Only status (queued / running / done / failed / cancelled), the queue position and a short error code; never the translator's log (it goes to a private file on the Jetson). Files: only those listed in `job.json` → `outputs`, copied per job |
| Login | API key in the `Authorization` header. One key file on the laptop (gitignored, like the Cloudflare token; Ansible Vault later) → Ansible writes it to the Jetson (root-only env file) and the Pi (`/etc/translator-api/key`, group `translator-client`). Never in git |
| Network | `network_mode: host`, listens on the Jetson's Tailscale IP `:8000` only. The Tailscale policy (only `tag:gateway`) and the host firewall (ADR 0005) both apply |
| Cleanup | The Pi deletes a job right after collecting it (`DELETE`); the translator's work folder is deleted after every job; jobs nobody collected are deleted after **1 h** |
| Deploy | Ansible (`ansible/translator-api.yml`) updates only this service, never the translator; a new translator release (`:stable` moved) rebuilds the image. 📝 *To do: build from the translator's latest GitHub release; today `:stable` is made on the Jetson by the translator repo's `scripts/release.sh`* |
| Pi side | Jetson not reachable → the website shows "Error: not available". *Since 2026-12-12: `GET /translate/api/status` → `{"online": true/false}` (asks the API's health check, 2 s timeout, cached 10 s)* |

## Alternatives considered

| Option | Why not |
|---|---|
| API inside the translator image, models always loaded (earlier plan) | Faster jobs, but ~4 GB used all the time; changes the translator project |
| API starts a new container per job (Docker socket) | Docker socket = root on the Jetson |
| Accept any video URL | The Jetson could be made to download from any site; YouTube only is enough for a showcase. Other sites can be added in the API later; the translator already supports them |
| Published Docker port (`ports:`) | Skips the host firewall (ADR 0007) |

## Consequences

- Each job loads the models again: measured 2026-11-30, a 19 s clip takes ~19 s
  in total, of which ~4 s is loading models. Acceptable.
- A Jetson restart loses waiting jobs; the visitor tries again.
- The public translation preview plan (removed 2026-12-14, when done): its Step 2 is replaced by this ADR.

## Applied (2026-11-30)

Built in steps on branch `feat/translator-api`, tested with a fake translator
(78 automatic tests), then end to end on the Jetson: Pi → API → released
translator → `video.mp4` with German audio. Deployed with Ansible; checks and
results in the [runbook](../runbooks/translator-api.md).

Changes from the proposal, decided while building:

| Topic | Proposal | Built |
|---|---|---|
| Waiting jobs | "a few" | 15, a visitor's replaced request keeps its place |
| Per visitor | not covered | one active job (`client` tag), cancel with `DELETE` |
| Cleanup | "a few hours" | deleted once collected, 1 h safety net |
| Key | Ansible Vault | gitignored file for now (📝 [Vault plan](../plans/ansible-vault.md) not started) |
| Who reaches `8000` | Pi only | Pi + owner's devices (owner reaches every lab port, ADR 0007); the key still applies |
| Models | same volumes as the translator | the API's own data folder; the translator's models read-only, offline |

