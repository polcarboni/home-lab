"""Pi backend for the translate page (decision D7).

The page talks ONLY to this service; it never knows the Jetson.
  POST   /translate/api/jobs                   {"url": "<YouTube link>", "target": "de"} → a job
  GET    /translate/api/jobs/<id>              status: position / seconds / error / the result
  DELETE /translate/api/jobs/<id>              cancel it (or delete its result)
  GET    /translate/api/jobs/<id>/files/<name> the video or subtitles (owner only);
                                               ?download=1 → saved as a file
                                               &subtitles=1 → the video with subtitles inside
  GET    /translate/api/video?url=<link>       title and channel (for the preview card)
  GET    /translate/api/languages              the target languages offered now
  GET    /translate/api/status                 {"online", "version", "commit"}: Jetson up? which release?
Each browser gets a random visitor cookie; a visitor only ever sees their own jobs.
Errors are short codes; the page turns them into text.

Start: uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8095
"""

import os
import secrets
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Cookie, FastAPI, HTTPException, Query, Response, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from app import youtube
from app.jetson import Jetson
from app.line import AlreadyRunning, Busy, Line
from app.links import video_id_from
from app.results import PackagingFailed, Results, with_subtitles

COOKIE = "translate_visitor"
COOKIE_DAYS = 1
API = "/translate/api"
STATUS_KEEP = 10.0  # seconds one Jetson check is reused for all visitors


class NewJob(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str = Field(max_length=300)
    target: str = Field(max_length=10)


def _setting(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"{name} is not set")
    return value


def create_app(
    languages: str | None = None,
    max_waiting: int | None = None,
    keep: float | None = None,
    results_dir: str | Path | None = None,
    jetson: Jetson | None = None,
    video_info: youtube.VideoInfo | None = None,
) -> FastAPI:
    """Settings from the environment unless given (tests).

    TRANSLATE_LANGUAGES:     offered target languages, e.g. "de,it" (as on the Jetson API)
    TRANSLATE_MAX_WAITING:   jobs that may wait, default 15
    TRANSLATE_KEEP_SECONDS:  a finished video stays this long, default 1800 (30 min)
    TRANSLATE_RESULTS_DIR:   where finished videos are kept (emptied at start)
    TRANSLATE_JETSON_URL:    the Jetson API, e.g. from /etc/translator-api/url
    TRANSLATE_JETSON_KEY_FILE: file with its key, e.g. /etc/translator-api/key
    """
    if languages is None:
        languages = os.environ.get("TRANSLATE_LANGUAGES", "")
    allowed = {lang.strip() for lang in languages.split(",") if lang.strip()}
    if not allowed:
        raise RuntimeError("TRANSLATE_LANGUAGES is empty: set e.g. TRANSLATE_LANGUAGES=de,it")
    if max_waiting is None:
        max_waiting = int(os.environ.get("TRANSLATE_MAX_WAITING", "15"))
    if keep is None:
        keep = float(os.environ.get("TRANSLATE_KEEP_SECONDS", "1800"))
    results = Results(results_dir or _setting("TRANSLATE_RESULTS_DIR"))
    if jetson is None:
        key = Path(_setting("TRANSLATE_JETSON_KEY_FILE")).read_text().strip()
        if len(key) < 32:
            raise RuntimeError("TRANSLATE_JETSON_KEY_FILE: key missing or too short")
        jetson = Jetson(_setting("TRANSLATE_JETSON_URL"), key)

    line = Line(max_waiting, keep, on_forget=results.delete)
    video_info = video_info or youtube.VideoInfo()
    stop = threading.Event()

    def cleaner() -> None:
        while not stop.wait(min(30.0, keep / 2)):
            line.expire()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        results.clear_all()  # videos of jobs from before a restart
        threading.Thread(target=jetson.run, args=(line, results, stop), daemon=True).start()
        threading.Thread(target=cleaner, daemon=True).start()
        yield
        stop.set()  # the worker cancels a running job on the Jetson

    # No /docs or /openapi.json pages.
    app = FastAPI(
        title="translate-web", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan
    )
    app.state.line = line  # tests reach the line here

    def refuse(code: int, reason: str):
        raise HTTPException(status_code=code, detail=reason)

    def for_page(answer: dict) -> dict:
        """Turn file names into addresses the page can use."""
        files = answer.pop("files", None)
        if files:
            base = f"{API}/jobs/{answer['id']}/files"
            answer["video"] = next((f"{base}/{n}" for n in files if n.endswith(".mp4")), None)
            # video.<lang>.vtt → {"lang": "de", "url": ...}
            answer["subtitles"] = [
                {"lang": n.split(".")[-2], "url": f"{base}/{n}"} for n in files if n.endswith(".vtt")
            ]
        return answer

    @app.get(f"{API}/languages")
    def offered_languages() -> dict:
        return {"languages": sorted(allowed)}

    checked = {"at": None, "answer": None}
    check_lock = threading.Lock()

    @app.get(f"{API}/status")
    def jetson_status() -> dict:
        # One check at a time: visitors arriving meanwhile wait (at most ~2 s)
        # and then get the same answer, without asking the Jetson again.
        with check_lock:
            now = time.monotonic()
            if checked["at"] is None or now - checked["at"] > STATUS_KEEP:
                health = jetson.health(timeout=2.0)
                checked["answer"] = {"online": health is not None, **(health or {"version": None, "commit": None})}
                checked["at"] = time.monotonic()
            return checked["answer"]

    @app.get(f"{API}/video")
    def video(url: str = Query(max_length=300)) -> dict:
        video_id = video_id_from(url)
        if video_id is None:
            refuse(status.HTTP_400_BAD_REQUEST, "bad_link")
        try:
            info = video_info.get(video_id)
        except youtube.NotFound:
            refuse(status.HTTP_404_NOT_FOUND, "video_not_found")
        except youtube.Unavailable:
            refuse(status.HTTP_503_SERVICE_UNAVAILABLE, "youtube_unavailable")
        return {"video_id": video_id, **info}

    @app.post(f"{API}/jobs", status_code=status.HTTP_202_ACCEPTED)
    def add_job(
        req: NewJob, response: Response, translate_visitor: str | None = Cookie(default=None)
    ) -> dict:
        video_id = video_id_from(req.url)
        if video_id is None:
            refuse(status.HTTP_400_BAD_REQUEST, "bad_link")
        if req.target not in allowed:
            refuse(status.HTTP_400_BAD_REQUEST, "bad_language")

        visitor = translate_visitor
        if not visitor or len(visitor) > 64:
            # New browser: a random tag, nothing about the person.
            visitor = secrets.token_urlsafe(16)
        # HttpOnly: page scripts can't read it. SameSite=Strict: other sites can't
        # make the browser send it (no requests on the visitor's behalf).
        response.set_cookie(
            COOKIE, visitor, max_age=COOKIE_DAYS * 86400, path="/translate/",
            httponly=True, samesite="strict", secure=True,
        )
        try:
            job = line.add(visitor, video_id, req.target)
        except AlreadyRunning:
            refuse(status.HTTP_409_CONFLICT, "already_running")
        except Busy:
            refuse(status.HTTP_429_TOO_MANY_REQUESTS, "busy")
        return for_page(line.view(job.id, visitor))

    @app.get(f"{API}/jobs/{{job_id}}")
    def get_job(job_id: str, translate_visitor: str | None = Cookie(default=None)) -> dict:
        answer = line.view(job_id, translate_visitor or "")
        if answer is None:
            refuse(status.HTTP_404_NOT_FOUND, "not_found")  # unknown or someone else's: same answer
        return for_page(answer)

    @app.delete(f"{API}/jobs/{{job_id}}")
    def cancel_job(job_id: str, translate_visitor: str | None = Cookie(default=None)) -> dict:
        result = line.cancel(job_id, translate_visitor or "")
        if result is None:
            refuse(status.HTTP_404_NOT_FOUND, "not_found")
        return {"id": job_id, "status": result}

    @app.get(f"{API}/jobs/{{job_id}}/files/{{name}}")
    def get_file(
        job_id: str,
        name: str,
        download: bool = False,
        subtitles: bool = False,
        translate_visitor: str | None = Cookie(default=None),
    ) -> FileResponse:
        # Only the owner, only names of this job's result
        result = line.result(job_id, translate_visitor or "")
        if result is None or name not in result["files"]:
            refuse(status.HTTP_404_NOT_FOUND, "not_found")
        path = results.path(job_id, name)
        if path is None:
            refuse(status.HTTP_404_NOT_FOUND, "not_found")
        media = "video/mp4" if name.endswith(".mp4") else "text/vtt"
        headers = {"Cache-Control": "private, no-store"}
        suffix = name.removeprefix("video")  # ".mp4", ".de.vtt"
        if download and subtitles and name == "video.mp4":
            try:
                path = with_subtitles(results, job_id, result["files"], result["target"])
            except PackagingFailed:
                refuse(status.HTTP_503_SERVICE_UNAVAILABLE, "packaging_failed")
            suffix = "-subtitles.mp4"
        if download:
            # ?download=1: "save as" with a readable name, e.g. jNQXAC9IVRw-de.mp4
            # (built from the checked id and language only)
            saved = f"{result['video_id']}-{result['target']}{suffix}"
            headers["Content-Disposition"] = f'attachment; filename="{saved}"'
        # FileResponse answers Range requests: the player can jump in the video.
        return FileResponse(path, media_type=media, headers=headers)

    return app
