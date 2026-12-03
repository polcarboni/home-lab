#!/usr/bin/env python3
"""Simulated Prometheus for the preview: answers /api/v1/query_range like the
real one (ADR 0008), with made-up history for the live view's graphs.

Recognises the queries of app/history.py by what they ask for (CPU, memory,
disk, temperature) and the server by instance="…". Values follow the time of
day and are the same for the same time, so a refresh doesn't jump. Gaps (no
data) as if the server was off: Jetson 15 min every 6 h, Pi 5 min every 12 h.

    python3 mock_prometheus.py 9290       # then web.py --prometheus http://127.0.0.1:9290
"""
import math
import re
import sys

from aiohttp import web

OFF = {"nvidia-jetson-orin-nx": (6 * 3600, 900), "raspberrypi": (12 * 3600, 300)}   # every, for (s)


def value(kind: str, server: str, t: int) -> float | None:
    every, length = OFF.get(server, (0, 0))
    if every and t % every < length:
        return None                                        # server off: no sample
    day = math.sin(2 * math.pi * (t % 86400) / 86400 - math.pi / 2)      # -1 at midnight, +1 at noon
    wobble = math.sin(t / 97) * 0.5 + math.sin(t / 23 + len(server)) * 0.5
    big = server.startswith("nvidia")
    if kind == "cpu":
        return max(0.5, (28 if big else 18) + 15 * day + 8 * wobble)
    if kind == "mem":
        return (52 if big else 34) + 6 * day + 2 * wobble
    if kind == "disk":
        return (49.0 if big else 31.0) + (t % 86400) / 86400 * 0.4   # fills slowly over the day
    if kind == "temp":
        return (46 if big else 52) + 6 * day + 2.5 * wobble
    return None


def kind_of(query: str) -> str:
    for word, kind in (("node_cpu", "cpu"), ("MemAvailable", "mem"), ("node_filesystem", "disk"),
                       ("temp", "temp")):
        if word in query:
            return kind
    return ""


async def query_range(request: web.Request) -> web.Response:
    q = request.query
    query, start, end, step = q["query"], int(float(q["start"])), int(float(q["end"])), int(float(q["step"]))
    m = re.search(r'instance="([^"]+)"', query)
    server, kind = (m.group(1) if m else ""), kind_of(query)
    values = [[t, f"{v:.3f}"] for t in range(start, end + 1, step)
              if (v := value(kind, server, t)) is not None]
    result = [{"metric": {"instance": server}, "values": values}] if kind and values else []
    return web.json_response({"status": "success", "data": {"resultType": "matrix", "result": result}})


def main() -> None:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9290
    app = web.Application()
    app.router.add_get("/api/v1/query_range", query_range)
    web.run_app(app, host="127.0.0.1", port=port, print=lambda _: None)


if __name__ == "__main__":
    main()
