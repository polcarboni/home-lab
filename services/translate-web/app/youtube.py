"""Title and channel of a YouTube video, from YouTube's public oEmbed service.

The address is built here from a checked 11-character id: nothing from the
visitor goes into it, so the backend can't be made to fetch anything else.
Answers are kept in memory (the same paste twice asks YouTube once).
"""

import logging
import threading
from collections import OrderedDict

import httpx

logger = logging.getLogger("uvicorn.error")  # shows in the uvicorn output

OEMBED = "https://www.youtube.com/oembed"
CACHE_SIZE = 500
TIMEOUT = 5.0


class NotFound(Exception):
    """Private, deleted or not a video."""


class Unavailable(Exception):
    """YouTube didn't answer in time."""


class VideoInfo:
    def __init__(self, client: httpx.Client | None = None):
        self._client = client or httpx.Client(timeout=TIMEOUT)
        self._cache: OrderedDict[str, dict] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, video_id: str) -> dict:
        """→ {"title": ..., "channel": ...}. Raises NotFound / Unavailable."""
        with self._lock:
            if video_id in self._cache:
                self._cache.move_to_end(video_id)
                return self._cache[video_id]
        url = f"https://www.youtube.com/watch?v={video_id}"
        try:
            r = self._client.get(OEMBED, params={"url": url, "format": "json"})
        except httpx.HTTPError as e:
            logger.warning("YouTube oEmbed not reachable: %s: %s", type(e).__name__, e)
            raise Unavailable from e
        if r.status_code in (400, 401, 403, 404):
            raise NotFound  # 401/403: private or embedding off; 404: no such video
        if r.status_code != 200:
            logger.warning(
                "YouTube oEmbed answered %s (redirect: %s)", r.status_code, r.headers.get("location")
            )
            raise Unavailable
        try:
            data = r.json()
        except ValueError as e:
            logger.warning("YouTube oEmbed answer is not JSON: %r", r.text[:100])
            raise Unavailable from e
        info = {
            "title": str(data.get("title", ""))[:200],
            "channel": str(data.get("author_name", ""))[:100],
        }
        with self._lock:
            self._cache[video_id] = info
            if len(self._cache) > CACHE_SIZE:
                self._cache.popitem(last=False)  # forget the oldest
        return info
