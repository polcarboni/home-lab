"""lab-live history (ADR 0018): past values of a server, from Prometheus.

The browser asks web.py for names only (server, metric, range); this module
turns them into a Prometheus query_range. No query text ever comes from the
browser, and Prometheus (owner-only) is reached only from web.py on the Pi.

Ranges and metrics: built-in defaults below, or a JSON file with the same
shape (--graphs, default /etc/lab-live/graphs.json if it exists), so they can
change without a code change. Per-person settings later go on top of this.
"""
import json
import math
import os
import time
import urllib.parse

from aiohttp import ClientError, ClientSession, ClientTimeout

DEFAULT_GRAPHS_FILE = "/etc/lab-live/graphs.json"

# Queries per metric, matching the agent's numbers (psutil):
#   cpu_pct   busy share of all cores       = 1 - idle rate
#   mem_pct   (total - available) / total
#   disk_pct  used / (used + available to users), like df and psutil (not / size:
#             the blocks reserved for root would make it lower than the card)
#   temp_c    hottest sensor, from hwmon or the thermal zones (like psutil: the
#             Jetson's hwmon has no temperatures, only its thermal zones do)
# $server: the server name (= Prometheus "instance" label, ADR 0008)
# $window: the step, at least 2 collection intervals (rate() needs 2 samples)
DEFAULTS = {
    "ranges": [
        {"id": "1m",  "label": "1 min", "seconds": 60,    "source": "live"},
        {"id": "1h",  "label": "1 h",   "seconds": 3600,  "source": "history", "step": 30},
        {"id": "6h",  "label": "6 h",   "seconds": 21600, "source": "history", "step": 120},
        {"id": "12h", "label": "12 h",  "seconds": 43200, "source": "history", "step": 240},
        {"id": "1d",  "label": "1 day", "seconds": 86400, "source": "history", "step": 480},
    ],
    "metrics": {
        "cpu_pct": '100 * (1 - avg by (instance) (rate(node_cpu_seconds_total{mode="idle",instance="$server"}[$window])))',
        "mem_pct": '100 * (1 - node_memory_MemAvailable_bytes{instance="$server"} / node_memory_MemTotal_bytes{instance="$server"})',
        "disk_pct": '100 * (node_filesystem_size_bytes{instance="$server",mountpoint="/"} - node_filesystem_free_bytes{instance="$server",mountpoint="/"})'
                    ' / (node_filesystem_size_bytes{instance="$server",mountpoint="/"} - node_filesystem_free_bytes{instance="$server",mountpoint="/"}'
                    ' + node_filesystem_avail_bytes{instance="$server",mountpoint="/"})',
        "temp_c": 'max by (instance) (max_over_time({__name__=~"node_hwmon_temp_celsius|node_thermal_zone_temp",'
                  'instance="$server"}[$window]))',
    },
    "scrape_s": 30,       # Prometheus collection interval (ansible: prometheus_scrape_interval)
}


def load_graphs(path: str | None) -> dict:
    """The ranges and metrics: from the file if there is one, else the defaults."""
    path = path or (DEFAULT_GRAPHS_FILE if os.path.isfile(DEFAULT_GRAPHS_FILE) else None)
    if not path:
        return DEFAULTS
    with open(path) as f:
        conf = json.load(f)
    return {**DEFAULTS, **conf}


def public(graphs: dict) -> dict:
    """What the page may know: the ranges, and which metrics have history (not the queries)."""
    return {"ranges": graphs["ranges"], "history": sorted(graphs["metrics"])}


class HistoryError(Exception):
    """Prometheus didn't answer as expected; the text is safe to show on the page."""


async def query(graphs: dict, prometheus: str, server: str, metric: str, range_id: str) -> dict:
    """{"step": s, "t": [...], "v": [...]}: one point per step over the range, None = no data (a gap).

    server/metric/range_id must already be checked against the known lists.
    """
    r = next(r for r in graphs["ranges"] if r["id"] == range_id)
    step = int(r["step"])
    window = max(step, 2 * int(graphs["scrape_s"]))
    promql = graphs["metrics"][metric].replace("$server", server).replace("$window", f"{window}s")
    end = math.floor(time.time() / step) * step                  # on a step boundary: steady points
    start = end - int(r["seconds"])
    url = f"{prometheus}/api/v1/query_range?" + urllib.parse.urlencode(
        {"query": promql, "start": start, "end": end, "step": step})
    try:
        async with ClientSession(timeout=ClientTimeout(total=10)) as s, s.get(url) as resp:
            body = await resp.json(content_type=None)
    except (ClientError, TimeoutError, ValueError) as e:
        raise HistoryError(f"Prometheus not reachable ({type(e).__name__})") from e
    if body.get("status") != "success":
        raise HistoryError(f"Prometheus: {body.get('error', 'unexpected answer')}")

    # Every step from start to end, so a missing point is a gap, not a straight line.
    found = {}
    for series in body["data"]["result"][:1]:                    # one series: one server
        for t, v in series["values"]:
            try:
                x = float(v)
                found[int(float(t))] = round(x, 2) if math.isfinite(x) else None
            except ValueError:
                pass
    times = list(range(start, end + 1, step))
    return {"step": step, "t": times, "v": [found.get(t) for t in times]}
