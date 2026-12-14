"""The worker: sends jobs from the Pi's line to the Jetson API, one at a time.

For each job (decision D7):
  1. POST /v1/jobs on the Jetson                 (busy there? wait and try again)
  2. GET its status every few seconds            (cancelled here? cancel there too)
  3. done → download the listed files into the Pi's results folder
  4. DELETE it on the Jetson                     (the Jetson keeps nothing, D6)
     (cancelled here → one DELETE there, which stops the translator)
  5. finish the job in the line: done / failed + a short error code
Only this module knows the Jetson. Making it "pull" later would only change this file.
"""

import logging
import re
import threading
import time

import httpx

from app.line import Job, Line
from app.results import PLAIN_NAME, Results

logger = logging.getLogger("uvicorn.error")  # shows in the uvicorn output

# The Pi sends one job at a time, so one fixed tag for the Jetson's per-visitor rule.
CLIENT_TAG = "pi"
# Jetson error codes → what the page may show
ERRORS = {"timeout": "timeout"}  # everything else → "failed"


class Unreachable(Exception):
    pass


class Jetson:
    def __init__(
        self,
        url: str,
        key: str,
        client: httpx.Client | None = None,
        poll: float = 2.0,
        retry: float = 5.0,
        give_up: float = 60.0,
    ):
        self.url = url.rstrip("/")
        self._client = client or httpx.Client(timeout=30.0)
        self._auth = {"Authorization": f"Bearer {key}"}
        self.poll = poll          # seconds between status questions
        self.retry = retry        # seconds to wait when the Jetson is busy
        self.give_up = give_up    # seconds without an answer before "not_available"

    # --- the loop ---

    def run(self, line: Line, results: Results, stop: threading.Event) -> None:
        while not stop.is_set():
            job = line.take_next(timeout=0.5)
            if job is None:
                continue
            try:
                self.process(job, line, results, stop)
            except Exception:
                logger.exception("translate worker: job %s", job.id)
                results.delete(job.id)
                line.finish(job.id, "failed", "failed")

    def process(self, job: Job, line: Line, results: Results, stop: threading.Event) -> None:
        try:
            remote = self._submit(job, stop)
        except Unreachable:
            line.finish(job.id, "failed", "not_available")
            return
        if remote is None:  # cancelled or stopping while waiting for the Jetson
            logger.info("job %s: cancelled before the Jetson took it", job.id)
            return
        logger.info("job %s: sent to the Jetson (its job %s)", job.id, remote)

        last_answer = time.monotonic()
        while True:
            if job.cancel_requested or stop.is_set():
                logger.info("job %s: cancelled, cancelling it on the Jetson", job.id)
                # One DELETE: the Jetson stops the translator; it forgets the cancelled
                # job by itself later. (A second DELETE right away raced its worker.)
                self._forget(remote)
                return
            try:
                state = self._get(f"/v1/jobs/{remote}")
                last_answer = time.monotonic()
            except Unreachable:
                if time.monotonic() - last_answer > self.give_up:
                    line.finish(job.id, "failed", "not_available")
                    return
                state = None
            if state and state["status"] == "done":
                logger.info("job %s: done on the Jetson, downloading %s", job.id, state.get("files"))
                files = self._download(remote, state.get("files", []), job.id, results)
                self._forget(remote)
                if files is None:
                    results.delete(job.id)
                    line.finish(job.id, "failed", "failed")
                else:
                    logger.info("job %s: ready on the Pi", job.id)
                    line.finish(job.id, "done", files=files)
                return
            if state and state["status"] in ("failed", "cancelled"):
                logger.warning("job %s: Jetson says %s (%s)", job.id, state["status"], state.get("error"))
                self._forget(remote)
                line.finish(job.id, "failed", ERRORS.get(state.get("error"), "failed"))
                return
            stop.wait(self.poll)

    # --- talking to the Jetson ---

    def health(self, timeout: float = 2.0) -> dict | None:
        """None if the Jetson doesn't answer within `timeout` s, else the translator
        release it runs: {"version": "v0.1.0", "commit": "cc8828b"} (None if odd)."""
        try:
            r = self._client.get(f"{self.url}/v1/health", headers=self._auth, timeout=timeout)
        except httpx.HTTPError:
            return None
        if r.status_code != 200:
            return None
        try:
            release = dict(r.json()["translator"])
        except (ValueError, KeyError, TypeError):
            release = {}
        version, revision = str(release.get("version")), str(release.get("revision"))
        return {
            "version": version if re.fullmatch(r"v\d+\.\d+\.\d+", version) else None,
            "commit": revision[:7] if re.fullmatch(r"[0-9a-f]{40}", revision) else None,
        }

    def _submit(self, job: Job, stop: threading.Event) -> str | None:
        """→ the Jetson's job id; None if cancelled meanwhile. Busy there → wait, retry."""
        body = {"video_id": job.video_id, "target": job.target, "client": CLIENT_TAG}
        started = time.monotonic()
        while not (job.cancel_requested or stop.is_set()):
            try:
                r = self._client.post(f"{self.url}/v1/jobs", json=body, headers=self._auth)
            except httpx.HTTPError as e:
                logger.warning("Jetson not reachable: %s", type(e).__name__)
                if time.monotonic() - started > self.give_up:
                    raise Unreachable from e
                stop.wait(self.retry)
                continue
            if r.status_code == 202:
                return r.json()["id"]
            if r.status_code in (409, 429):  # still busy with an older job: wait
                logger.info("job %s: Jetson busy (%s %s), trying again in %g s",
                            job.id, r.status_code, r.json().get("detail"), self.retry)
                stop.wait(self.retry)
                continue
            logger.warning("Jetson refused the job: %s %s", r.status_code, r.text[:200])
            raise Unreachable
        return None

    def _get(self, path: str) -> dict:
        try:
            r = self._client.get(f"{self.url}{path}", headers=self._auth)
        except httpx.HTTPError as e:
            raise Unreachable from e
        if r.status_code != 200:
            raise Unreachable
        return r.json()

    def _download(self, remote: str, names: list, job_id: str, results: Results) -> list[str] | None:
        """Copy the listed files into the Pi's results folder. None if anything is odd."""
        if not names or not all(isinstance(n, str) and PLAIN_NAME.fullmatch(n) for n in names):
            return None
        folder = results.job_folder(job_id)
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        for name in names:
            part = folder / (name + ".part")
            try:
                with self._client.stream(
                    "GET", f"{self.url}/v1/jobs/{remote}/files/{name}", headers=self._auth
                ) as r:
                    if r.status_code != 200:
                        return None
                    with open(part, "wb") as f:
                        for chunk in r.iter_bytes():
                            f.write(chunk)
            except (httpx.HTTPError, OSError):
                return None
            part.rename(folder / name)  # complete files only
        return names

    def _forget(self, remote: str) -> None:
        try:
            self._client.delete(f"{self.url}/v1/jobs/{remote}", headers=self._auth)
        except httpx.HTTPError:
            pass  # the Jetson deletes uncollected jobs after 1 h anyway
