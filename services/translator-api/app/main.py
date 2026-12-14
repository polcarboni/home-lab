"""Translator API on the Jetson (ADR 0013).

Step 3e: health check + job requests + a runner that executes one job at a time,
with a waiting limit (429 busy), a timeout, short error codes and a private log.
Jobs can be cancelled; each visitor (client tag) has at most one active job.
Step 4: finished files are moved to jobs/<job id>/ and can be downloaded;
DELETE on a finished job deletes them; uncollected jobs are deleted after 1 h.
GET /v1/status shows the running job and the waiting line.
Everything is protected by the API key.
Start: uvicorn app.main:create_app --factory --host <tailscale-ip> --port 8000
"""

import hmac
import json
import os
import re
import secrets
import shlex
import shutil
import signal
import subprocess
import threading
import time
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field

MIN_KEY_LENGTH = 32
DEFAULT_MAX_WAITING = 15  # jobs waiting, plus the one running
DEFAULT_TIMEOUT_SECONDS = 15 * 60
DEFAULT_KEEP_SECONDS = 60 * 60  # finished jobs nobody collected (ADR 0013, D6)

# The released translator's version and commit (image labels, passed in by
# Ansible). Anything else is not shown.
VERSION = re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+")
REVISION = re.compile(r"[0-9a-f]{40}")

# The same for every job (ADR 0013 "Fixed limits"): first 30 s only, cut at a
# keyframe (fast), one dubbed audio track, browser format (MP4 + .vtt subtitles).
# --output-name: files are video.mp4 and video.<lang>.vtt, never the video title.
FIXED_ARGS = [
    "--end", "30", "--fast-cut", "--single-audio", "--format", "mp4", "--output-name", "video",
]


class JobRequest(BaseModel):
    """What the Pi may send. Anything else (extra fields, a full URL) → 422."""

    model_config = ConfigDict(extra="forbid")

    # A YouTube video ID: exactly 11 letters, digits, - or _
    video_id: str = Field(pattern=r"^[A-Za-z0-9_-]{11}$")
    target: str
    # Random tag for the visitor, made by the Pi (e.g. a hash of the session).
    # Never a name or an IP: the Jetson keeps no visitor data.
    client: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")


def create_app(
    api_key: str | None = None,
    languages: str | None = None,
    command: list[str] | None = None,
    data_dir: str | Path | None = None,
    max_waiting: int | None = None,
    timeout: float | None = None,
    keep: float | None = None,
    workdir: str | Path | None = None,
    translator_version: str | None = None,
    translator_revision: str | None = None,
) -> FastAPI:
    """Build the app. Settings come from the environment unless given (tests).

    TRANSLATOR_API_KEY:   the shared key, at least 32 characters
    TRANSLATOR_LANGUAGES: allowed target languages, comma separated, e.g. "de,it"
    TRANSLATOR_CMD:       the translator program, e.g. "python -m app.main"
    TRANSLATOR_DATA_DIR:  where the translator writes videos/<video_id>/
    TRANSLATOR_MAX_WAITING:     jobs that may wait, default 15; more → 429 busy
    TRANSLATOR_TIMEOUT_SECONDS: a job running longer is stopped, default 900 (15 min)
    TRANSLATOR_KEEP_SECONDS:    finished jobs not collected are deleted, default 3600 (1 h)
    TRANSLATOR_WORKDIR:   folder the translator is started in (optional; in the
                          container /app, so "python -m app.main" finds the
                          translator's package, not this API's, which is also "app")
    TRANSLATOR_VERSION, TRANSLATOR_REVISION: the translator release, e.g. "v0.1.0"
                          and its commit (optional; shown by /v1/health, odd → null)
    """
    if api_key is None:
        api_key = os.environ.get("TRANSLATOR_API_KEY", "")
    if len(api_key) < MIN_KEY_LENGTH:
        # Refuse to start without a proper key, never run open.
        raise RuntimeError(
            f"TRANSLATOR_API_KEY is missing or shorter than {MIN_KEY_LENGTH} characters"
        )

    if languages is None:
        languages = os.environ.get("TRANSLATOR_LANGUAGES", "")
    allowed = {lang.strip() for lang in languages.split(",") if lang.strip()}
    if not allowed:
        raise RuntimeError("TRANSLATOR_LANGUAGES is empty: set e.g. TRANSLATOR_LANGUAGES=de,it")

    if command is None:
        # shlex.split: "python -m app.main" → ["python", "-m", "app.main"], no shell involved
        command = shlex.split(os.environ.get("TRANSLATOR_CMD", ""))
    if not command:
        raise RuntimeError("TRANSLATOR_CMD is empty: set the translator program to run")

    if data_dir is None:
        data_dir = os.environ.get("TRANSLATOR_DATA_DIR", "")
    if not data_dir:
        raise RuntimeError("TRANSLATOR_DATA_DIR is empty: set the translator's data folder")
    videos_dir = Path(data_dir) / "videos"
    # Translator output goes here: readable on the Jetson only, never sent by the API.
    log_file = Path(data_dir) / "logs" / "translator-api.log"
    # Finished files, one folder per job: two jobs for the same video don't mix.
    jobs_dir = Path(data_dir) / "jobs"

    if max_waiting is None:
        max_waiting = int(os.environ.get("TRANSLATOR_MAX_WAITING", DEFAULT_MAX_WAITING))
    if timeout is None:
        timeout = float(os.environ.get("TRANSLATOR_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS))
    if keep is None:
        keep = float(os.environ.get("TRANSLATOR_KEEP_SECONDS", DEFAULT_KEEP_SECONDS))
    if workdir is None:
        workdir = os.environ.get("TRANSLATOR_WORKDIR") or None  # unset or empty: our own folder
    if workdir is not None and not Path(workdir).is_dir():
        raise RuntimeError(f"TRANSLATOR_WORKDIR is not a folder: {workdir}")

    if translator_version is None:
        translator_version = os.environ.get("TRANSLATOR_VERSION", "")
    if translator_revision is None:
        translator_revision = os.environ.get("TRANSLATOR_REVISION", "")
    translator = {
        "version": translator_version if VERSION.fullmatch(translator_version) else None,
        "revision": translator_revision if REVISION.fullmatch(translator_revision) else None,
    }

    if max_waiting < 1 or timeout <= 0 or keep <= 0:
        raise RuntimeError(
            "TRANSLATOR_MAX_WAITING, TRANSLATOR_TIMEOUT_SECONDS and TRANSLATOR_KEEP_SECONDS must be > 0"
        )

    # job id → job. In memory only: a restart loses everything (ADR 0013).
    jobs: dict[str, dict] = {}
    # The worker thread writes `jobs` while request threads read it: always hold the lock.
    lock = threading.Lock()
    # Job ids waiting to run, oldest first. A deque, not queue.Queue: a cancelled
    # job is taken out of the middle and frees its place at once.
    # Only touched while holding the lock. The running job is not in it.
    waiting: deque[str] = deque()
    # Wakes the worker when a job is added or on shutdown. Uses the same lock.
    wake = threading.Condition(lock)
    # The running job and its translator process (None when idle).
    running: dict = {"job": None, "proc": None}
    # client tag → that visitor's latest job id: one active job per visitor.
    by_client: dict[str, str] = {}
    # Set on shutdown: the worker starts nothing new after that.
    stopping = threading.Event()

    def finish(
        job_id: str, new_status: str, error: str | None = None, files: list[str] | None = None
    ) -> None:
        with lock:
            job = jobs.get(job_id)
            if job is None or job["status"] == "cancelled":
                # Cancelled while running (and maybe already deleted by a DELETE
                # that came while the translator was still stopping): keep that,
                # not "failed"; drop any files.
                shutil.rmtree(jobs_dir / job_id, ignore_errors=True)
                return
            job["status"] = new_status
            job["finished_at"] = time.monotonic()  # for the 1 h cleanup
            if error:
                job["error"] = error
            if files:
                job["files"] = files

    def open_log():
        log_file.parent.mkdir(parents=True, exist_ok=True)
        # 0o600: only the service user can read it
        fd = os.open(log_file, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        return os.fdopen(fd, "ab")

    def stop(proc: subprocess.Popen) -> None:
        # The translator may start helpers (e.g. ffmpeg): stop its whole process group.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass  # already gone

    def cancel_locked(job_id: str) -> None:
        """Cancel a queued or running job; finished jobs stay as they are.
        The caller holds the lock."""
        job = jobs[job_id]
        if job["status"] == "queued":
            waiting.remove(job_id)  # its place is free at once
        elif job["status"] == "running":
            # No process yet (just being started): run_job sees "cancelled" and stops it.
            if running["proc"] is not None:
                stop(running["proc"])
        else:
            return
        job["status"] = "cancelled"
        job["finished_at"] = time.monotonic()

    def forget_locked(job_id: str) -> None:
        """Delete a job's files and the job itself. The caller holds the lock."""
        shutil.rmtree(jobs_dir / job_id, ignore_errors=True)
        job = jobs.pop(job_id)
        if by_client.get(job["client"]) == job_id:
            del by_client[job["client"]]

    def is_plain_name(name: object) -> bool:
        # "video.mp4" yes; "../x", "/etc/passwd", "a/b", ".hidden" no
        return (
            isinstance(name, str)
            and name != ""
            and not name.startswith(".")
            and "/" not in name
            and "\\" not in name
        )

    def collect(job_id: str, video_id: str) -> list[str] | None:
        """Move the files listed in the translator's job.json to jobs/<job_id>/.
        Only those: work files (source video, transcripts...) stay behind.
        None if the list is missing or names anything odd."""
        src = videos_dir / video_id
        try:
            names = json.loads((src / "job.json").read_text())["outputs"]
        except (OSError, ValueError, KeyError, TypeError):
            return None
        if not isinstance(names, list) or not names:
            return None
        for name in names:
            if not is_plain_name(name):
                return None
            path = src / name
            if path.is_symlink() or not path.is_file():
                return None
        dest = jobs_dir / job_id
        dest.mkdir(parents=True, exist_ok=True)
        for name in names:
            shutil.move(src / name, dest / name)
        return names

    def run_job(job_id: str) -> None:
        with lock:
            if job_id not in jobs:
                return  # deleted before it started
            video_id = jobs[job_id]["video_id"]
            target = jobs[job_id]["target"]

        # The folder is per video, not per job: remove what an earlier job left,
        # so this job's result can't be mixed with old files.
        # Safe path: video_id matched ^[A-Za-z0-9_-]{11}$, so no "/" or "..".
        shutil.rmtree(videos_dir / video_id, ignore_errors=True)

        # The translator doesn't need our key: don't hand it down.
        child_env = {k: v for k, v in os.environ.items() if k != "TRANSLATOR_API_KEY"}
        # Argument list, no shell: every item reaches the program as one argument.
        url = f"https://www.youtube.com/watch?v={video_id}"
        args = [*command, "--url", url, "--targets", target, *FIXED_ARGS]
        with open_log() as log:
            # Local time, like the translator's own log lines (the container gets /etc/localtime)
            stamp = datetime.now().astimezone().isoformat(timespec="seconds")
            log.write(f"--- {stamp} job {job_id} start: {video_id} {target}\n".encode())
            log.flush()
            try:
                # start_new_session: own process group, so stop() reaches its helpers too
                proc = subprocess.Popen(
                    args,
                    cwd=workdir,  # None: same folder as the API
                    env=child_env,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
            except OSError as e:  # e.g. program not found
                log.write(f"--- job {job_id} could not start: {e}\n".encode())
                finish(job_id, "failed", "start_error")
                return
            with lock:
                running["proc"] = proc
                # Shutdown, cancel or delete came while we were starting it: stop it at once.
                if stopping.is_set() or jobs.get(job_id, {}).get("status", "cancelled") == "cancelled":
                    stop(proc)
            try:
                code: int | None = proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                stop(proc)
                proc.wait()
                code = None
            finally:
                with lock:
                    running["proc"] = None
            log.write(f"--- job {job_id} end: exit code {code}\n".encode())

        files = collect(job_id, video_id) if code == 0 else None
        # The Jetson keeps nothing else of the job (D6): delete the translator's folder.
        shutil.rmtree(videos_dir / video_id, ignore_errors=True)

        if code is None:
            finish(job_id, "failed", "timeout")
        elif code != 0:
            finish(job_id, "failed", "translator_error")
        elif files is None:
            finish(job_id, "failed", "no_output")  # exit 0 but no usable job.json
        else:
            finish(job_id, "done", files=files)

    def worker() -> None:
        # Runs forever, one job at a time: the Jetson has one GPU.
        while True:
            with wake:
                # Sleep (no CPU) until a job is added or the server stops.
                while not waiting and not stopping.is_set():
                    wake.wait()
                if stopping.is_set():
                    return  # server is stopping: leave the rest (in memory, lost anyway)
                job_id = waiting.popleft()
                jobs[job_id]["status"] = "running"
                jobs[job_id]["started_at"] = time.monotonic()
                running["job"] = job_id
            try:
                run_job(job_id)
            except Exception:
                # Unexpected (e.g. disk full): mark the job failed, keep the worker alive.
                # Nothing in here may end the worker thread: it is the only one.
                try:
                    finish(job_id, "failed", "internal_error")
                except Exception:
                    pass
            finally:
                with lock:
                    running["job"] = None

    def cleaner() -> None:
        # Safety net (D6): the Pi normally deletes a job right after collecting it.
        # Finished jobs still here after `keep` seconds are deleted.
        # stopping.wait: sleeps, but returns at once on shutdown.
        while not stopping.wait(min(60.0, keep / 2)):
            now = time.monotonic()
            with lock:
                old = [
                    job_id
                    for job_id, job in jobs.items()
                    if "finished_at" in job and now - job["finished_at"] > keep
                ]
                for job_id in old:
                    forget_locked(job_id)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        # Files from before a restart belong to jobs we no longer know: delete them.
        shutil.rmtree(jobs_dir, ignore_errors=True)
        # Started when the server starts, not when the app is built.
        # daemon=True: they don't keep the process alive on shutdown.
        threading.Thread(target=worker, name="translator-worker", daemon=True).start()
        threading.Thread(target=cleaner, name="translator-cleaner", daemon=True).start()
        yield
        # Server stopping: don't leave a translator running on the GPU.
        # Flag and process are read together under the lock, so a translator
        # started at the same moment is stopped either here or by the worker.
        with wake:
            stopping.set()
            proc = running["proc"]
            wake.notify_all()  # wake the worker if it is waiting for jobs
        if proc is not None:
            stop(proc)

    bearer = HTTPBearer(auto_error=False)

    def require_key(creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> None:
        given = creds.credentials if creds else ""
        # compare_digest: same time for every wrong key (no guessing by timing)
        if not hmac.compare_digest(given.encode(), api_key.encode()):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="not allowed",
                headers={"WWW-Authenticate": "Bearer"},
            )

    # No /docs or /openapi.json: nothing is readable without the key.
    app = FastAPI(
        title="translator-api",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        dependencies=[Depends(require_key)],
        lifespan=lifespan,
    )

    @app.get("/v1/health")
    def health() -> dict:
        return {"status": "ok", "translator": translator}

    @app.get("/v1/status")
    def queue_status() -> dict:
        # For the Pi (and testing): what runs now and who waits, in order.
        # The translator reports no progress, so only the time used and the
        # time left before the timeout are known, not when it will finish.
        now = time.monotonic()
        with lock:
            current = None
            job_id = running["job"]
            if job_id is not None and jobs[job_id]["status"] == "running":
                job = jobs[job_id]
                used = now - job["started_at"]
                current = {
                    "id": job_id,
                    "client": job["client"],
                    "video_id": job["video_id"],
                    "target": job["target"],
                    "seconds": int(used),
                    "timeout_in": max(0, int(timeout - used)),
                }
            line = [
                {"position": i, "id": w, "client": jobs[w]["client"]}
                for i, w in enumerate(waiting, start=1)
            ]
        return {"running": current, "waiting": line, "max_waiting": max_waiting}

    @app.post("/v1/jobs", status_code=status.HTTP_202_ACCEPTED)
    def create_job(req: JobRequest) -> dict:
        if req.target not in allowed:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="language not allowed",
            )
        # Random, unguessable id (not a counter): one visitor can't read another's job.
        job_id = secrets.token_urlsafe(16)
        # All checks and changes in one locked step: no other request can slip in between.
        with wake:
            prev_id = by_client.get(req.client)
            prev = jobs[prev_id]["status"] if prev_id in jobs else None
            if prev == "running":
                # The visitor's translation is already running: keep it, refuse the new one.
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="already running")
            # A queued job of the same visitor is replaced, so its place counts as free.
            replacing = prev == "queued"
            if len(waiting) - replacing >= max_waiting:
                raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="busy")
            jobs[job_id] = {
                "video_id": req.video_id,
                "target": req.target,
                "client": req.client,
                "status": "queued",
            }
            if replacing:
                # The new request takes the old one's place in the line:
                # changing your mind doesn't send you to the back.
                place = waiting.index(prev_id)
                cancel_locked(prev_id)  # takes the old one out
                waiting.insert(place, job_id)
            else:
                waiting.append(job_id)
            by_client[req.client] = job_id
            wake.notify()  # wake the worker
        return {"id": job_id, "status": "queued"}

    @app.get("/v1/jobs/{job_id}")
    def get_job(job_id: str) -> dict:
        with lock:
            job = dict(jobs[job_id]) if job_id in jobs else None  # copy under the lock
            if job and job["status"] == "queued":
                job["position"] = waiting.index(job_id) + 1  # 1 = next to run
        if job is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="no such job")
        answer = {"id": job_id, "status": job["status"]}
        if "position" in job:
            answer["position"] = job["position"]
        if "error" in job:
            answer["error"] = job["error"]  # a short code only, never the log
        if "files" in job:
            answer["files"] = job["files"]  # names to download, e.g. video.mp4
        return answer

    @app.get("/v1/jobs/{job_id}/files/{name}")
    def get_file(job_id: str, name: str) -> FileResponse:
        with lock:
            files = jobs[job_id].get("files", []) if job_id in jobs else []
        # Only names from the job's own list: no other path can be asked for.
        if name not in files:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="no such file")
        return FileResponse(jobs_dir / job_id / name, filename=name)

    @app.delete("/v1/jobs/{job_id}")
    def cancel_job(job_id: str) -> dict:
        # Queued → taken out of the line; running → translator stopped (status "cancelled").
        # Finished (done / failed / cancelled) → files and job deleted: the Pi calls
        # this right after collecting the result (D6). Afterwards the id is unknown (404).
        with lock:
            if job_id not in jobs:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="no such job")
            if jobs[job_id]["status"] in ("queued", "running"):
                cancel_locked(job_id)
                return {"id": job_id, "status": "cancelled"}
            forget_locked(job_id)
        return {"id": job_id, "status": "deleted"}

    return app
