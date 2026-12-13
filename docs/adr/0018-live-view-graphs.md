# ADR 0018: Graphs in the live view, from Prometheus history

- **Status:** Accepted (deployed 2026-12-03)
- **Date:** 2026-12-03

> **Update 2026-12-14:** the ranges and metrics are built into
> `services/live-view/app/history.py`; `/etc/lab-live/graphs.json` is an optional
> override with the same shape, **not** deployed by Ansible. Per-person ranges:
> idea. History of GPU, GPU temperature, power and the users list: 📝 planned
> (ADR 0008 phase 5).

## Context

The live view ([ADR 0009](0009-live-view.md)) shows each server's values of
**this second**. The owner wants graphs of the recent past, per value, with
ranges of **1 min, 1 h, 6 h, 12 h, 1 day** (how far back), changeable later
and, later still, per person. Showing only, no download.

Facts:

- The live view stores nothing on purpose: nothing runs while nobody
  watches. A graph of the last day cannot come from it.
- **Prometheus** on the Pi ([ADR 0008](0008-monitoring-prometheus-grafana.md))
  already stores CPU, memory, disk and temperature of the Pi and the Jetson,
  every **30 s**, for **30 days**. Its `instance` labels are the same server
  names the live view uses. Not stored yet: GPU, GPU temperature, power
  (ADR 0008 phase 5) and the users list.
- Prometheus (`9090`) is reachable by the owner only.

## Decision

```
browser ── /events (as today, 1 s) ──────────────▶ web.py ─▶ agents      → live values + last 1 min
browser ── /history?server=…&metric=…&range=6h ─▶ web.py ─▶ Prometheus  → 1 h … 1 day
                                                    (127.0.0.1:9090)
```

| Part | Choice |
|---|---|
| **History source** | Prometheus, through web.py (`/history`). The browser never talks to Prometheus, which stays owner-only |
| **What the browser may ask** | Only names from a list (server, metric, range). web.py builds the query; no query text from the browser |
| **Ranges** | "How far back". Each range has its own point spacing, so a graph has about 60–180 points: 1 min = the live values (1 s, kept in the browser, gone on reload); 1 h = 30 s; 6 h = 2 min; 12 h = 4 min; 1 day = 8 min |
| **Changeable later** | Ranges and metrics (name, Prometheus query) in **one config list** (Ansible → `/etc/lab-live/graphs.json`); the page builds its buttons from it. Per-person settings later = a layer on top of this list, keyed by the Tailscale login (not built now) |
| **Drawing** | **uPlot** (small, made for time series), bundled into `app.js` by esbuild; colours from the website's CSS variables |
| **On the page** | One small graph per value under each card (Pi 4, Jetson 7), 2 side by side, 1 on a phone; one row of range buttons above the cards, for all of them. Adjusted while building |
| **Preview** | `dev/preview.sh` gets a simulated Prometheus answer, so graphs work on the laptop without the Pi |

## Alternatives considered

| Option | Why not |
|---|---|
| Browser keeps the history itself | Only what was seen while the page was open; gone on reload. Kept only for "1 min" |
| web.py keeps a ring buffer | Only while web.py runs (it exits 60 s after the last visitor); breaks "nothing runs when nobody watches" if kept running |
| A new database (SQLite, InfluxDB, …) | A second copy of what Prometheus already stores, plus a collector that runs all the time |
| Grafana panels embedded in the page | Grafana is owner-only (login); a second look; members would need access to Grafana |
| Own SVG drawing | More code (axes, labels, hover) for the same result; uPlot is ~45 KB |

## Consequences

**Positive**

- No new storage and no new always-running process: Prometheus already runs.
- Ranges and metrics change in one file, not in the code.
- Prometheus is asked only while a page is open.

**Negative / accepted**

- History is as fine as Prometheus collects: 30 s. Between "1 min" (live, 1 s)
  and "1 h" (30 s) there is a step in detail.
- GPU, GPU temperature, power and the users list have no history until they
  are stored in Prometheus (ADR 0008 phase 5): their graphs show the live
  minute only.
- VPN members see the history of the servers through the page, while
  Prometheus itself stays owner-only: same values as the live view, only
  older.
