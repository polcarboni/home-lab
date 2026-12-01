"""Finished videos on the Pi: <results folder>/<job id>/video.mp4, video.<lang>.vtt
(+ video.subtitled.mp4 when downloaded with subtitles inside).

Only the line decides when a folder goes (new request, 30 min, delete, restart).
"""

import re
import shutil
import subprocess
import threading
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


# --- the video with its subtitles inside (download option) ---

# 2-letter codes (file names) → 3-letter codes (MP4 track language)
LANG3 = {"de": "deu", "it": "ita", "es": "spa", "pt": "por", "fr": "fra", "en": "eng"}
SUBTITLED = "video.subtitled.mp4"
_package_lock = threading.Lock()  # one ffmpeg at a time on the Pi


class PackagingFailed(Exception):
    pass


def with_subtitles(results: Results, job_id: str, files: list[str], target: str) -> Path:
    """video.mp4 + its video.<lang>.vtt files → one MP4 with switchable subtitle tracks
    (translated language first and switched on). Made once, kept with the result."""
    folder = results.job_folder(job_id)
    out = folder / SUBTITLED
    with _package_lock:
        if out.is_file():
            return out
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg is None:
            raise PackagingFailed("ffmpeg not installed")
        subs = [n for n in files if n.endswith(".vtt")]
        subs.sort(key=lambda n: n.split(".")[-2] != target)  # translated language first
        args = [ffmpeg, "-y", "-loglevel", "error", "-i", str(folder / "video.mp4")]
        for name in subs:
            args += ["-i", str(folder / name)]
        args += ["-map", "0:v", "-map", "0:a"]
        for i in range(len(subs)):
            args += ["-map", f"{i + 1}:s"]
        # copy video and audio as they are (no re-encoding); subtitles → MP4's text format
        args += ["-c:v", "copy", "-c:a", "copy", "-c:s", "mov_text"]
        for i, name in enumerate(subs):
            lang = name.split(".")[-2]
            args += [f"-metadata:s:s:{i}", f"language={LANG3.get(lang, 'und')}",
                     f"-disposition:s:{i}", "default" if i == 0 else "0"]
        part = folder / (SUBTITLED + ".part.mp4")
        args += ["-movflags", "+faststart", str(part)]
        # argument list, no shell; never longer than a minute
        try:
            subprocess.run(args, check=True, timeout=60, capture_output=True)
        except (subprocess.SubprocessError, OSError) as e:
            part.unlink(missing_ok=True)
            raise PackagingFailed(str(e)) from e
        part.rename(out)
        return out
