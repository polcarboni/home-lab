# Runbook: translator API (Jetson)

Goal: a small HTTP service on the Jetson that runs the released video
translator for the Pi, one job at a time, reachable only over Tailscale and
only with a key ([ADR 0013](../adr/0013-translator-api.md)).

Status: deployed with Ansible and checked 2026-11-30 (results in section 4).
Reboot test passed 2026-12-14 (section 9).

## 1. How it works

```
Pi (caller) ──Tailscale :8000 + key──▶ translator-api container (Jetson)
                                         │ one job at a time, first 30 s only
                                         ▼
                              released translator (youtube-translator:stable, GPU)
```

| Part | Where | Notes |
|---|---|---|
| API container | Jetson, `/opt/translator-api` | Built `FROM youtube-translator:stable`; listens on the Jetson's **Tailscale address** `:8000` only; `restart: unless-stopped` |
| Data | Jetson, `/var/lib/translator-api` (root, `0700`) | `videos/` (translator work, deleted after each job), `jobs/` (results), `logs/translator-api.log` (private) |
| Models | Jetson, `~/youtube-translator/data/models` | The translator's models, mounted **read-only**, offline (`HF_HUB_OFFLINE=1`) |
| Key + address for callers | Pi, `/etc/translator-api/key` (root:`translator-client`, `0640`), `/etc/translator-api/url` | The Pi backend (later) runs as a member of `translator-client` |

| File in the repo | Becomes |
|---|---|
| `ansible/translator-api.yml` | The playbook (Jetson part + Pi part) |
| `ansible/group_vars/all/translator-api.yml` | Settings: languages, limits, folders, base image |
| `[translator_api]`, `[translator_api_client]` in `ansible/inventory.ini` | Which node runs the API, which nodes call it |
| `ansible/secrets/translator-api-key` (gitignored) | The key, written to both ends |
| `services/translator-api/` (`Dockerfile`, `compose.yml`, `app/`) | `/opt/translator-api/` on the Jetson |

The Jetson's Tailscale address is looked up while the playbook runs
(`tailscale ip -4`), so it's never stored in the repo.

**Who can reach port 8000:** the Pi (Tailscale policy grant) and the owner's
devices (admins reach every lab port), the latter only with the key. Members
can't (policy test `deny: tag:gpu:8000`). Nothing on the LAN: the API listens
on the Tailscale address and the firewall opens `8000` only on `tailscale0`.

All `ansible-playbook` commands run on the **laptop**, from `~/home-lab/ansible`.

---

## 2. Before you start

| Need | Check | Expected |
|---|---|---|
| Translator release image | Jetson: `docker images youtube-translator` | a `stable` line (else in the translator repo: `scripts/release.sh vX.Y.Z`) |
| A voice per allowed language | Jetson: `ls ~/youtube-translator/data/models/piper` | `de  it` (models are read-only for the API) |
| The key file | Laptop: `ls -l ansible/secrets/translator-api-key` | `-rw-------`, 65 bytes |

Make the key once (never shown, never in git):

```bash
(umask 077; openssl rand -hex 32 > secrets/translator-api-key)
```

## 3. Deploy

```bash
ansible-playbook translator-api.yml --check --diff -K
```

**Expected:** `failed=0`. On the very first run, "Container is running" and
"Rebuild and restart" fail and are **ignored**: `/opt/translator-api` doesn't
exist yet in a dry run. The `api.env` and `Key` tasks show `changed` but no
diff (the key is never printed).

```bash
ansible-playbook translator-api.yml --diff -K
```

**Expected:** `failed=0`; the image is built (~1 min the first time). Run it
again: **`changed=0`** on both hosts.

Check the container on the Jetson:

```bash
docker inspect -f '{{ index .Config.Labels "com.docker.compose.project.working_dir" }} | restart={{ .HostConfig.RestartPolicy.Name }}' translator-api-translator-api-1
```

**Expected:** `/opt/translator-api | restart=unless-stopped`

## 4. Checks

On the **Pi**, a helper that adds the key (read with `sudo`, never shown):

```bash
J=$(cat /etc/translator-api/url)
api() { curl -sS -w '\n[HTTP %{http_code}]\n' -H @<(sudo sed 's/^/Authorization: Bearer /' /etc/translator-api/key) "$@"; }
post() { api -H 'Content-Type: application/json' -d "$1" $J/v1/jobs; }
```

| Test | Where | Command | Expected | 2026-11-30 |
|---|---|---|---|---|
| Listens on Tailscale only | Jetson | `ss -ltn 'sport = :8000'` | one line, `100.64.0.x:8000` | ✅ |
| Health with the key | Pi | `api $J/v1/health` | `{"status":"ok","translator":{"version":"v0.1.0",…}}` `200` | ✅ |
| No key | Pi | `curl -sS $J/v1/health` | `401` | ✅ |
| Old / wrong key | Pi | (the step-5 test key) | `401` | ✅ |
| Owner's laptop, no key | Laptop | `curl -sS -m 5 http://$(tailscale ip -4 nvidia-jetson-orin-nx):8000/v1/health` | `401` (network allowed, key refused) | ✅ |
| Language not allowed | Pi | `post '{"video_id":"jNQXAC9IVRw","target":"fr","client":"t"}'` | `422 language not allowed` | ✅ |
| A path as video id | Pi | `post '{"video_id":"../../etc/x","target":"de","client":"t"}'` | `422` | ✅ |
| Extra field | Pi | `post '{"video_id":"jNQXAC9IVRw","target":"de","client":"t","url":"https://example.com"}'` | `422` | ✅ |
| IP as visitor tag | Pi | `post '{"video_id":"jNQXAC9IVRw","target":"de","client":"1.2.3.4"}'` | `422` | ✅ |
| Unknown job / docs page | Pi | `api $J/v1/jobs/not-a-job`, `api $J/docs` | `404`, `404` | ✅ |
| Member device | member PC | port 8000 on the Jetson | times out | policy test only |

## 5. A real job from the Pi

```bash
R=$(post '{"video_id":"jNQXAC9IVRw","target":"de","client":"pi-test"}'); echo "$R"
ID=$(echo "$R" | head -n 1 | python3 -c 'import sys, json; print(json.load(sys.stdin)["id"])')
while sleep 5; do api $J/v1/jobs/$ID; done     # Ctrl+C once it says done
```

**Expected:** `running`, then `done` with
`"files":["video.mp4","video.en.vtt","video.de.vtt"]`. Measured 2026-11-30: a
19 s video took **~19 s** (download 6, transcribe 6, translate 4, voice 2,
assemble 1).

```bash
mkdir -p ~/tr-result
for f in video.mp4 video.en.vtt video.de.vtt; do api -f -o ~/tr-result/$f $J/v1/jobs/$ID/files/$f; done
api -X DELETE $J/v1/jobs/$ID          # → "deleted": the Jetson's copy is gone
```

Watch the translator working (Jetson):

```bash
sudo tail -f /var/lib/translator-api/logs/translator-api.log
```

## 6. Change settings or the key

| Change | Edit | Then |
|---|---|---|
| Languages, limits, timeout | `ansible/group_vars/all/translator-api.yml` | run the playbook: the container is recreated |
| The key | `(umask 077; openssl rand -hex 32 > secrets/translator-api-key)` | run the playbook: Jetson and Pi get the new key together |
| The API code | `services/translator-api/app/` (tests: `pytest`) | run the playbook: the image is rebuilt |

A new language needs a Piper voice in the translator's models first (they are
read-only for the API).

## 7. Update the translator

The translator is never changed here; a new **release** is used.
📝 Planned: deploy the latest **GitHub release** of the translator repo (once it's
public), as for every lab service built from the owner's repos.
Today:

1. In the translator repo on the Jetson: `git tag vX.Y.Z` and
   `scripts/release.sh vX.Y.Z` (builds, smoke-tests, then moves `:stable`).
2. Run the playbook. It notices that `:stable` has a new image ID (stored in
   `/opt/translator-api/base-image-id`) and rebuilds the API image on it.
3. Run a real job (section 5).

Back to the old release: `docker tag youtube-translator:<old tag> youtube-translator:stable`,
then run the playbook again.

## 8. Troubleshooting

| Symptom | Look at |
|---|---|
| `Failed to connect` from the Pi | Jetson: `docker ps --filter name=translator-api`; `docker logs translator-api-translator-api-1` (start errors name the missing setting) |
| `401` with the key | Key files differ: run the playbook (it writes both ends) |
| `429 busy` | 15 jobs already waiting: `api $J/v1/status` |
| Job `failed` | `api $J/v1/jobs/<id>` → `error`, then the private log (section 5) |

| Error code | Meaning |
|---|---|
| `timeout` | Ran longer than 5 min (`translator_api_timeout`) |
| `translator_error` | The translator exited with an error (see the log) |
| `no_output` | It finished but listed no usable files |
| `start_error` | The translator program couldn't start |
| `internal_error` | Unexpected error in the API |

The container log has no request lines (`--no-access-log`): job ids stay out
of it. The translator's own output goes only to the private log file.

## 9. Reboot test

Proves `restart: unless-stopped`: the API comes back without any command.

1. Jetson: `sudo reboot`.
2. Pi, 1–2 min later: `api $J/v1/health`.

**Expected:** `Failed to connect` while it boots, then `{"status":"ok"}` `200`.

✅ 2026-12-14: the Jetson had rebooted (`uptime -s`: 2026-12-13 23:31:46); the
container came back by itself (`docker ps`: `translator-api-translator-api-1 Up 20 hours`).

## 10. Roll back / remove

```bash
# Jetson
sudo docker compose -f /opt/translator-api/compose.yml down
sudo rm -rf /opt/translator-api /var/lib/translator-api
docker rmi translator-api:local
# Pi
sudo rm -rf /etc/translator-api && sudo groupdel translator-client
```

Then remove the two groups from `ansible/inventory.ini`. The translator, its
image and its data are not touched.

## 11. Open points

- 📝 **Log rotation:** `logs/translator-api.log` grows with every job. Add a
  logrotate rule (or size limit) before heavy use.
- 📝 **Non-root container:** it runs as root, like the translator. Try UID 1000
  later (the translator may write caches where a non-root user can't).
- 📝 **Key in Ansible Vault:** with the Cloudflare token, see
  [the Vault plan](../plans/ansible-vault.md).
- Idea: the live view shows the queue (`GET /v1/status`);
  other GPU services share the same queue.
