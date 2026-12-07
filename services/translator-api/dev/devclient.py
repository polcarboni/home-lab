"""Tiny client for the API started by dev/serve.sh (standard library only).

The key is read from the private file serve.sh wrote; it is never printed.
"""

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

STATE = Path(os.environ.get("XDG_RUNTIME_DIR", "/nonexistent")) / "tr-dev"


def _settings() -> tuple[str, str]:
    try:
        header = (STATE / "auth-header").read_text().strip()
        port = (STATE / "port").read_text().strip()
    except OSError:
        sys.exit("no key: start dev/serve.sh first")
    return f"http://127.0.0.1:{port}", header.split(": ", 1)[1]


def call(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    """→ (HTTP status, JSON answer). Raises ConnectionError if the server is down."""
    base, auth = _settings()
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method)
    req.add_header("Authorization", auth)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")
    except urllib.error.URLError as e:
        raise ConnectionError(str(e.reason)) from None
