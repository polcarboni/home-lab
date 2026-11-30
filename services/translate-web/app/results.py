"""Finished videos on the Pi: <results folder>/<job id>/video.mp4, video.<lang>.vtt.

Only the line decides when a folder goes (new request, 30 min, delete, restart).
"""

import re
import shutil
from pathlib import Path

PLAIN_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")  # "video.mp4", never "../x"
JOB_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class Results:
    def __init__(self, folder: str | Path):
        self.folder = Path(folder)

    def clear_all(self) -> None:
        """At start: files of jobs from before a restart (the line is gone)."""
        shutil.rmtree(self.folder, ignore_errors=True)
        self.folder.mkdir(parents=True, mode=0o700)

    def job_folder(self, job_id: str) -> Path:
        if not JOB_ID.fullmatch(job_id):
            raise ValueError("bad job id")
        return self.folder / job_id

    def path(self, job_id: str, name: str) -> Path | None:
        """The file, if the name is plain and it exists."""
        if not PLAIN_NAME.fullmatch(name) or not JOB_ID.fullmatch(job_id):
            return None
        path = self.folder / job_id / name
        return path if path.is_file() and not path.is_symlink() else None

    def delete(self, job_id: str) -> None:
        if JOB_ID.fullmatch(job_id):
            shutil.rmtree(self.folder / job_id, ignore_errors=True)
