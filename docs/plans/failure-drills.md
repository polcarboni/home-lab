# Plan: failure drills and speed measurements

Status: 📝 planned (2026-12-14). Moved from the gateway plan (2026-11-18,
removed when its other steps were done).

## Goal

Know how the lab breaks and how it comes back, before it happens for real.
Each drill: what is expected, what actually happens, how it recovers, with
real output for a portfolio write-up.

## Failure drills

| # | Drill | What to watch |
|---|---|---|
| 1 | Pi off (or Tailscale down on the Pi) | Public website and pages, lab site, what members see; recovery after start |
| 2 | Jetson off | Translator page ("not reachable"), translate backend status, live view card `offline` |
| 3 | GPU busy (a long job running) | Translate queue, waiting visitors, live view values |
| 4 | Disk full (Pi, Jetson) | Which service fails first, what the logs say, how to free space |

Already seen by chance: the Jetson's reboot on 2026-12-13, the translator API
came back by itself ([translator API runbook](../runbooks/translator-api.md), section 9).

## Speed measurements

Does the hop through the Pi slow downloads? Expected: barely, the home upload
is the slowest link. Measure, don't guess:

- `iperf3` Jetson ↔ Pi and Pi ↔ a remote laptop;
- `tailscale netcheck` / `tailscale ping` (direct or relayed);
- results as a table in the write-up.

## Related

- Alerts when something is down: [ADR 0008](../adr/0008-monitoring-prometheus-grafana.md), phase 4 (📝).
