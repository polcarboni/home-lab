"""YouTube link → video id. Same rules as the page (website repo: tools/translate/translate.js).

Checked here again: anyone can send a request without the page.
"""

import re
from urllib.parse import parse_qs, urlsplit

VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
MAX_LENGTH = 300


def video_id_from(text: str) -> str | None:
    """The 11-character video id, or None if this isn't a YouTube video link.

    Accepted: youtube.com/watch?v=ID, youtu.be/ID, youtube.com/shorts|embed|live|v/ID
    (also www., m., music.), or a bare ID. Lookalikes (youtube.com.evil.com) are not.
    """
    value = text.strip()
    if len(value) > MAX_LENGTH:
        return None
    if VIDEO_ID.fullmatch(value):
        return value

    parts = urlsplit(value if "://" in value else "https://" + value)
    if parts.scheme not in ("http", "https"):
        return None
    host = (parts.hostname or "").lower()
    host = re.sub(r"^(www|m|music)\.", "", host)
    segments = parts.path.split("/")  # "/shorts/ID" → ["", "shorts", "ID"]

    video_id = None
    if host == "youtu.be" and len(segments) > 1:
        video_id = segments[1]
    elif host in ("youtube.com", "youtube-nocookie.com"):
        if parts.path == "/watch":
            values = parse_qs(parts.query).get("v", [])
            video_id = values[0] if len(values) == 1 else None
        elif len(segments) > 2 and segments[1] in ("shorts", "embed", "live", "v"):
            video_id = segments[2]
    return video_id if video_id and VIDEO_ID.fullmatch(video_id) else None
