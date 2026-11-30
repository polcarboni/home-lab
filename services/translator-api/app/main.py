"""Translator API on the Jetson (ADR 0013).

Step 3c: health check + job requests + a runner that executes one job at a time.
Everything is protected by the API key.
Start: uvicorn app.main:create_app --factory --host <tailscale-ip> --port 8000
"""

import hmac
import os
import queue
import secrets
import shlex
import shutil
import subprocess
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field

MIN_KEY_LENGTH = 32


class JobRequest(BaseModel):
    """What the Pi may send. Anything else (extra fields, a full URL) → 422."""

    model_config = ConfigDict(extra="forbid")

    # A YouTube video ID: exactly 11 letters, digits, - or _
    video_id: str = Field(pattern=r"^[A-Za-z0-9_-]{11}$")
    target: str


def create_app(
    api_key: str | None = None,
    languages: str | None = None,
    command: list[str] | None = None,
    data_dir: str | Path | None = None,
) -> FastAPI:
    """Build the app. Settings come from the environment unless given (tests).

    TRANSLATOR_API_KEY:   the shared key, at least 32 characters
    TRANSLATOR_LANGUAGES: allowed target languages, comma separated, e.g. "de,it"
    TRANSLATOR_CMD:       the translator program, e.g. "python -m app.main"
    TRANSLATOR_DATA_DIR:  where the translator writes videos/<video_id>/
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

    # job id → job. In memory only: a restart loses everything (ADR 0013).
    jobs: dict[str, dict] = {}
    # The worker thread writes `jobs` while request threads read it: always hold the lock.
    lock = threading.Lock()
    # Job ids waiting to run, oldest first. Queue does its own locking.
    pending: queue.Queue[str] = queue.Queue()

    def set_status(job_id: str, new_status: str) -> None:
        with lock:
            jobs[job_id]["status"] = new_status

    def run_job(job_id: str) -> None:
        with lock:
            video_id = jobs[job_id]["video_id"]
            target = jobs[job_id]["target"]
            jobs[job_id]["status"] = "running"

        # The folder is per video, not per job: remove what an earlier job left,
        # so this job's result can't be mixed with old files.
        # Safe path: video_id matched ^[A-Za-z0-9_-]{11}$, so no "/" or "..".
        shutil.rmtree(videos_dir / video_id, ignore_errors=True)

        # The translator doesn't need our key: don't hand it down.
        child_env = {k: v for k, v in os.environ.items() if k != "TRANSLATOR_API_KEY"}
        # Argument list, no shell: every item reaches the program as one argument.
        args = [*command, "--url", f"https://www.youtube.com/watch?v={video_id}", "--targets", target]
        # Output is dropped for now (ADR 0013: never logs). Step 3d: private log file.
        result = subprocess.run(
            args, env=child_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        set_status(job_id, "done" if result.returncode == 0 else "failed")

    def worker() -> None:
        # Runs forever, one job at a time: the Jetson has one GPU.
        while True:
            job_id = pending.get()  # waits here until a job arrives
            try:
                run_job(job_id)
            except Exception:
                # e.g. program not found: mark the job failed, keep the worker alive
                set_status(job_id, "failed")

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        # Started when the server starts, not when the app is built.
        # daemon=True: it doesn't keep the process alive on shutdown.
        threading.Thread(target=worker, name="translator-worker", daemon=True).start()
        yield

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
        with lock:
            jobs[job_id] = {"video_id": req.video_id, "target": req.target, "status": "queued"}
        pending.put(job_id)
        return {"id": job_id, "status": "queued"}

    @app.get("/v1/jobs/{job_id}")
    def get_job(job_id: str) -> dict:
        with lock:
            job = jobs.get(job_id)
            current = job["status"] if job else None
        if current is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="no such job")
        return {"id": job_id, "status": current}

    return app
