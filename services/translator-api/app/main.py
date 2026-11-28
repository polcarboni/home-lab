"""Translator API on the Jetson (ADR 0013).

Step 3a: health check + job requests (kept in memory, nothing runs yet).
Everything is protected by the API key.
Start: uvicorn app.main:create_app --factory --host <tailscale-ip> --port 8000
"""

import hmac
import os
import secrets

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


def create_app(api_key: str | None = None, languages: str | None = None) -> FastAPI:
    """Build the app. Key and languages come from the environment unless given (tests).

    TRANSLATOR_API_KEY:   the shared key, at least 32 characters
    TRANSLATOR_LANGUAGES: allowed target languages, comma separated, e.g. "de,it"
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

    # job id → job. In memory only: a restart loses everything (ADR 0013).
    jobs: dict[str, dict] = {}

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
        jobs[job_id] = {"video_id": req.video_id, "target": req.target, "status": "queued"}
        return {"id": job_id, "status": "queued"}

    @app.get("/v1/jobs/{job_id}")
    def get_job(job_id: str) -> dict:
        job = jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="no such job")
        return {"id": job_id, "status": job["status"]}

    return app
