"""Fakes for the tests: the Jetson API and YouTube, without any network."""

import time

import httpx

from app.jetson import Jetson
from app.youtube import VideoInfo

KEY = "k" * 32
NAMES = ["video.mp4", "video.en.vtt", "video.de.vtt"]


class FakeJetson:
    """Behaves like the translator API (ADR 0013) for one job at a time."""

    def __init__(self, polls=2, outcome="done", error="translator_error", files=NAMES,
                 busy_first=0, down=False, contents=None, translator=None):
        self.contents = contents or {}  # file name → bytes (default: "content of <name>")
        self.polls, self.outcome, self.error, self.files = polls, outcome, error, files
        self.busy_first, self.down = busy_first, down
        self.translator = translator or {}  # what /v1/health reports
        self.calls: list[tuple[str, str]] = []
        self.asked: dict[str, int] = {}
        self.cancelled: set[str] = set()
        self.count = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("no route")
        self.calls.append((request.method, request.url.path))
        if request.headers.get("authorization") != f"Bearer {KEY}":
            return httpx.Response(401, json={"detail": "not allowed"})
        if request.url.path == "/v1/health":
            return httpx.Response(200, json={"status": "ok", "translator": self.translator})
        parts = request.url.path.strip("/").split("/")  # v1 jobs <id> [files <name>]
        if request.method == "POST":
            if self.busy_first:
                self.busy_first -= 1
                return httpx.Response(429, json={"detail": "busy"})
            self.count += 1
            remote = f"remote{self.count}"
            self.asked[remote] = 0
            return httpx.Response(202, json={"id": remote, "status": "queued"})
        remote = parts[2]
        if request.method == "DELETE":
            self.cancelled.add(remote)
            return httpx.Response(200, json={"id": remote, "status": "deleted"})
        if len(parts) == 5:  # a file
            name = parts[4]
            return httpx.Response(200, content=self.contents.get(name, f"content of {name}".encode()))
        self.asked[remote] += 1
        if self.asked[remote] <= self.polls:
            return httpx.Response(200, json={"id": remote, "status": "running"})
        if self.outcome == "done":
            return httpx.Response(200, json={"id": remote, "status": "done", "files": self.files})
        return httpx.Response(200, json={"id": remote, "status": "failed", "error": self.error})

    def jetson(self, give_up=0.3) -> Jetson:
        client = httpx.Client(transport=httpx.MockTransport(self.handler))
        return Jetson("http://jetson:8000", KEY, client=client, poll=0.02, retry=0.02, give_up=give_up)


def fake_youtube(calls: list | None = None) -> VideoInfo:
    calls = calls if calls is not None else []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        asked = request.url.params["url"]
        if asked.endswith("jNQXAC9IVRw"):
            return httpx.Response(200, json={"title": "Me at the zoo", "author_name": "jawed", "html": "<iframe>"})
        if asked.endswith("slowslowslo"):
            raise httpx.ConnectTimeout("too slow")
        return httpx.Response(404, text="Not Found")

    return VideoInfo(httpx.Client(transport=httpx.MockTransport(handler)))


def wait_for(client, job_id, statuses=("done", "failed", "cancelled"), seconds=5) -> dict:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        answer = client.get(f"/translate/api/jobs/{job_id}").json()
        if answer.get("status") in statuses:
            return answer
        time.sleep(0.02)
    raise AssertionError(f"still {answer} after {seconds} s")
