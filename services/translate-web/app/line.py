"""The waiting line on the Pi (decision D7): in memory, one job runs at a time.

Rules per visitor (the random cookie tag):
  - their job is still waiting  → a new request replaces it, in the same place
  - their job is running        → a new request is refused (AlreadyRunning)
  - their job is finished       → a new request deletes it and its files (D6)
  - the line is full            → refused (Busy)
Finished jobs (and their files) are forgotten after `keep` seconds.
The worker (app/jetson.py) only uses take_next() and finish().
A restart loses the line (SQLite comes before this runs as a service).
"""

import secrets
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field


class Busy(Exception):
    """The line is full."""


class AlreadyRunning(Exception):
    """This visitor's job is running: they can't start another."""


@dataclass
class Job:
    id: str
    visitor: str
    video_id: str
    target: str
    status: str = "queued"  # queued → running → done / failed; or cancelled
    error: str | None = None
    files: list[str] = field(default_factory=list)  # done: names in its results folder
    started_at: float | None = None
    finished_at: float | None = None
    # Set when a RUNNING job is cancelled: the worker must also stop it on the Jetson.
    cancel_requested: bool = False


FINISHED = ("done", "failed", "cancelled")


class Line:
    def __init__(
        self,
        max_waiting: int = 15,
        keep: float = 1800,
        on_forget: Callable[[str], None] | None = None,
    ):
        if max_waiting < 1 or keep <= 0:
            raise ValueError("max_waiting and keep must be > 0")
        self.max_waiting = max_waiting
        self.keep = keep
        self._on_forget = on_forget or (lambda job_id: None)  # deletes the job's files
        self._jobs: dict[str, Job] = {}
        self._waiting: deque[str] = deque()        # job ids, oldest first; not the running one
        self._latest: dict[str, str] = {}          # visitor → their latest job id
        self._lock = threading.Lock()
        self._wake = threading.Condition(self._lock)  # wakes take_next()

    # --- used by the page's API ---

    def add(self, visitor: str, video_id: str, target: str) -> Job:
        with self._wake:
            prev = self._jobs.get(self._latest.get(visitor, ""))
            if prev and prev.status == "running":
                raise AlreadyRunning
            replacing = prev is not None and prev.status == "queued"
            finished_before = prev is not None and prev.status in FINISHED  # before replacing
            if len(self._waiting) - replacing >= self.max_waiting:
                raise Busy
            job = Job(secrets.token_urlsafe(16), visitor, video_id, target)
            self._jobs[job.id] = job
            if replacing:
                # Same place in the line: changing your mind doesn't send you to the back.
                place = self._waiting.index(prev.id)
                self._waiting[place] = job.id
                self._mark_cancelled(prev)
            else:
                self._waiting.append(job.id)
            if finished_before:
                self._forget(prev)  # one result per visitor (D6)
            self._latest[visitor] = job.id
            self._wake.notify()
            return job

    def view(self, job_id: str, visitor: str) -> dict | None:
        """What the page may see of a job, or None (unknown or someone else's)."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.visitor != visitor:
                return None
            answer: dict = {"id": job.id, "status": job.status}
            if job.status == "queued":
                answer["position"] = self._waiting.index(job.id) + 1  # 1 = next
            elif job.status == "running":
                answer["seconds"] = int(time.monotonic() - job.started_at)
            elif job.status == "failed":
                answer["error"] = job.error
            elif job.status == "done":
                answer["files"] = list(job.files)
                answer["expires_in"] = max(0, int(job.finished_at + self.keep - time.monotonic()))
            return answer

    def result(self, job_id: str, visitor: str) -> dict | None:
        """The visitor's finished result: {files, video_id, target}; None if none or not theirs."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.visitor != visitor or job.status != "done":
                return None
            return {"files": list(job.files), "video_id": job.video_id, "target": job.target}

    def cancel(self, job_id: str, visitor: str) -> str | None:
        """Queued/running → "cancelled"; finished → "deleted" (files too).
        None if not theirs."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.visitor != visitor:
                return None
            if job.status == "queued":
                self._waiting.remove(job.id)
                self._mark_cancelled(job)
                return "cancelled"
            if job.status == "running":
                job.cancel_requested = True  # the worker stops it on the Jetson
                self._mark_cancelled(job)
                return "cancelled"
            self._forget(job)
            return "deleted"

    def expire(self) -> None:
        """Forget finished jobs (and their files) older than `keep`."""
        now = time.monotonic()
        with self._lock:
            for job in list(self._jobs.values()):
                if job.status in FINISHED and now - job.finished_at > self.keep:
                    self._forget(job)

    # --- used by the worker ---

    def take_next(self, timeout: float | None = None) -> Job | None:
        """Wait for the next job and mark it running. None after `timeout` seconds."""
        with self._wake:
            if not self._wake.wait_for(lambda: self._waiting, timeout):
                return None
            job = self._jobs[self._waiting.popleft()]
            job.status = "running"
            job.started_at = time.monotonic()
            return job

    def finish(
        self, job_id: str, status: str, error: str | None = None, files: list[str] | None = None
    ) -> None:
        """done or failed. A job cancelled meanwhile stays cancelled (its files go)."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            if job.status == "cancelled":
                self._on_forget(job.id)  # files downloaded too late: delete them
                return
            job.status = status
            job.error = error
            job.files = files or []
            job.finished_at = time.monotonic()

    # ---

    def _mark_cancelled(self, job: Job) -> None:
        job.status = "cancelled"
        job.finished_at = time.monotonic()

    def _forget(self, job: Job) -> None:
        del self._jobs[job.id]
        if self._latest.get(job.visitor) == job.id:
            del self._latest[job.visitor]
        self._on_forget(job.id)
