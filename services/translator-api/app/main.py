"""Translator API on the Jetson (ADR 0013).

Step 3e: health check + job requests + a runner that executes one job at a time,
with a waiting limit (429 busy), a timeout, short error codes and a private log.
Jobs can be cancelled; each visitor (client tag) has at most one active job.
Everything is protected by the API key.
Start: uvicorn app.main:create_app --factory --host <tailscale-ip> --port 8000
"""

import hmac
import os
import secrets
import shlex
import shutil
import signal
import subprocess
import threading
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field

MIN_KEY_LENGTH = 32
DEFAULT_MAX_WAITING = 15  # jobs waiting, plus the one running
DEFAULT_TIMEOUT_SECONDS = 15 * 60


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
) -> FastAPI:
    """Build the app. Settings come from the environment unless given (tests).

    TRANSLATOR_API_KEY:   the shared key, at least 32 characters
    TRANSLATOR_LANGUAGES: allowed target languages, comma separated, e.g. "de,it"
    TRANSLATOR_CMD:       the translator program, e.g. "python -m app.main"
    TRANSLATOR_DATA_DIR:  where the translator writes videos/<video_id>/
    TRANSLATOR_MAX_WAITING:     jobs that may wait, default 15; more → 429 busy
    TRANSLATOR_TIMEOUT_SECONDS: a job running longer is stopped, default 900 (15 min)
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

    if max_waiting is None:
        max_waiting = int(os.environ.get("TRANSLATOR_MAX_WAITING", DEFAULT_MAX_WAITING))
    if timeout is None:
        timeout = float(os.environ.get("TRANSLATOR_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS))
    if max_waiting < 1 or timeout <= 0:
        raise RuntimeError("TRANSLATOR_MAX_WAITING and TRANSLATOR_TIMEOUT_SECONDS must be > 0")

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

    def finish(job_id: str, new_status: str, error: str | None = None) -> None:
        with lock:
            if jobs[job_id]["status"] == "cancelled":
                return  # cancelled while running: keep that, not "failed"
            jobs[job_id]["status"] = new_status
            if error:
                jobs[job_id]["error"] = error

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

    def run_job(job_id: str) -> None:
        with lock:
            video_id = jobs[job_id]["video_id"]
            target = jobs[job_id]["target"]

        # The folder is per video, not per job: remove what an earlier job left,
        # so this job's result can't be mixed with old files.
        # Safe path: video_id matched ^[A-Za-z0-9_-]{11}$, so no "/" or "..".
        shutil.rmtree(videos_dir / video_id, ignore_errors=True)

        # The translator doesn't need our key: don't hand it down.
        child_env = {k: v for k, v in os.environ.items() if k != "TRANSLATOR_API_KEY"}
        # Argument list, no shell: every item reaches the program as one argument.
        args = [*command, "--url", f"https://www.youtube.com/watch?v={video_id}", "--targets", target]
        with open_log() as log:
            stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
            log.write(f"--- {stamp} job {job_id} start: {video_id} {target}\n".encode())
            log.flush()
            try:
                # start_new_session: own process group, so stop() reaches its helpers too
                proc = subprocess.Popen(
                    args,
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
                # Shutdown or cancel came while we were starting it: stop it at once.
                if stopping.is_set() or jobs[job_id]["status"] == "cancelled":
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

        if code is None:
            finish(job_id, "failed", "timeout")
        elif code == 0:
            finish(job_id, "done")
        else:
            finish(job_id, "failed", "translator_error")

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
                running["job"] = job_id
            try:
                run_job(job_id)
            except Exception:
                # Unexpected (e.g. disk full): mark the job failed, keep the worker alive
                finish(job_id, "failed", "internal_error")
            finally:
                with lock:
                    running["job"] = None

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        # Started when the server starts, not when the app is built.
        # daemon=True: it doesn't keep the process alive on shutdown.
        threading.Thread(target=worker, name="translator-worker", daemon=True).start()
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
        return {"status": "ok"}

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
            prev = jobs[prev_id]["status"] if prev_id else None
            if prev == "running":
                # The visitor's translation is already running: keep it, refuse the new one.
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="already running")
            # A queued job of the same visitor is replaced, so its place counts as free.
            replacing = prev == "queued"
            if len(waiting) - replacing >= max_waiting:
                raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="busy")
            if replacing:
                cancel_locked(prev_id)
            jobs[job_id] = {"video_id": req.video_id, "target": req.target, "status": "queued"}
            waiting.append(job_id)
            by_client[req.client] = job_id
            wake.notify()  # wake the worker
        return {"id": job_id, "status": "queued"}

    @app.get("/v1/jobs/{job_id}")
    def get_job(job_id: str) -> dict:
        with lock:
            job = dict(jobs[job_id]) if job_id in jobs else None  # copy under the lock
        if job is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="no such job")
        answer = {"id": job_id, "status": job["status"]}
        if "error" in job:
            answer["error"] = job["error"]  # a short code only, never the log
        return answer

    @app.delete("/v1/jobs/{job_id}")
    def cancel_job(job_id: str) -> dict:
        # Queued → taken out of the line; running → translator stopped.
        # Already finished → nothing to do, the answer shows its status.
        with lock:
            if job_id not in jobs:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="no such job")
            cancel_locked(job_id)
            current = jobs[job_id]["status"]
        return {"id": job_id, "status": current}

    return app
