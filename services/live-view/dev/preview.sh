#!/usr/bin/env bash
# Preview the live view page on the laptop with simulated servers (no Pi, no Jetson needed).
#
#   services/live-view/dev/preview.sh [LOOK_DIR]
#
# Starts, until Ctrl+C:
#   - two simulated agents (mock_agent.py): raspberrypi on 127.0.0.1:9201,
#     nvidia-jetson-orin-nx on 127.0.0.1:9202, started per connection like the
#     real ones; each is down now and then (schedule in mock_agent.py)
#   - a simulated Prometheus on 127.0.0.1:9290 (mock_prometheus.py): history for the graphs
#   - esbuild in watch mode: a change in the page's src/*.ts rebuilds dist/app.js at once
#   - web.py on http://127.0.0.1:8090 with the website's look from LOOK_DIR
#     (default: the last website deploy). The website files are only read, never changed.
#
# /users/ as a member sees it (no keys, homes, login addresses): ROLE=view services/live-view/dev/preview.sh
# (the preview has no Tailscale: --auth off gives every visitor this role, default admin).
# The home page's device icon for a phone or tablet: KIND=mobile services/live-view/dev/preview.sh
#
# Other ports: PAGE_PORT=8091 PI_PORT=9211 JETSON_PORT=9212 PROM_PORT=9291 services/live-view/dev/preview.sh
#
# The page's source is in the website repo, tools/lab/ (default ~/website/tools/lab;
# other copy: PAGES=/path/to/tools/lab services/live-view/dev/preview.sh).
#
# Edit tools/lab/index.html or tools/lab/src/*.ts: the page reloads itself (web.py --dev-reload).
# A restart of the preview reloads it too.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
LV="$(dirname "$HERE")"                                   # services/live-view
LOOK="${1:-$HOME/.cache/home-lab/website-deploy/_site}"
PAGES="${PAGES:-$HOME/website/tools/lab}"
[ -f "$PAGES/index.html" ] || { echo "No lab page source in $PAGES (index.html missing)."; \
  echo "Point PAGES at the website repo's tools/lab: PAGES=~/website/tools/lab $0"; exit 1; }

[ -f "$LOOK/css/style.css" ] || { echo "No website look in $LOOK (css/style.css missing)."; \
  echo "Give a website build: $0 ~/website/_site"; exit 1; }
[ -d "$PAGES/node_modules" ] || (cd "$PAGES" && npm ci --no-audit --no-fund)

# Ports: the page and the two simulated servers. Stop before starting anything
# if one is taken (e.g. a preview already running in another terminal).
PAGE_PORT="${PAGE_PORT:-8090}" PI_PORT="${PI_PORT:-9201}" JETSON_PORT="${JETSON_PORT:-9202}" PROM_PORT="${PROM_PORT:-9290}"
for port in "$PAGE_PORT" "$PI_PORT" "$JETSON_PORT" "$PROM_PORT"; do
  if ss -Htln "sport = :$port" | grep -q .; then
    echo "Port $port is already in use (a preview running in another terminal?)."
    echo "Stop it with Ctrl+C there, or pick other ports: PAGE_PORT=8091 PI_PORT=9211 JETSON_PORT=9212 $0"
    exit 1
  fi
done

pids=()
cleanup() { kill "${pids[@]}" 2>/dev/null || true; wait 2>/dev/null || true; echo "preview stopped"; }
trap cleanup EXIT

python3 "$HERE/mock_prometheus.py" "$PROM_PORT" &      # simulated history (graphs 1 h … 1 day)
pids+=($!)
systemd-socket-activate -l "127.0.0.1:$PI_PORT" -a --inetd python3 "$HERE/mock_agent.py" raspberrypi 2>/dev/null &
pids+=($!)
systemd-socket-activate -l "127.0.0.1:$JETSON_PORT" -a --inetd python3 "$HERE/mock_agent.py" nvidia-jetson-orin-nx 2>/dev/null &
pids+=($!)
# Same as `npm run watch`, but --watch=forever: a background job gets no
# terminal input, and plain --watch stops when its input closes.
# exec: esbuild takes the subshell's place, so stopping that PID stops esbuild.
(cd "$PAGES" && exec node_modules/.bin/esbuild src/main.ts --bundle --target=es2020 \
  --loader:.css=text --outfile=dist/app.js --watch=forever --log-level=warning) &
pids+=($!)
# Experiment: the /users/ page's script, rebuilt the same way.
(cd "$PAGES" && exec node_modules/.bin/esbuild src/users.ts --bundle --target=es2020 \
  --outfile=dist/users.js --watch=forever --log-level=warning) &
pids+=($!)

LAB_LIVE_PAGES="$PAGES" python3 "$LV/app/web.py" \
  --listen "127.0.0.1:$PAGE_PORT" \
  --prometheus "http://127.0.0.1:$PROM_PORT" \
  --agent "raspberrypi=127.0.0.1:$PI_PORT" \
  --agent "nvidia-jetson-orin-nx=127.0.0.1:$JETSON_PORT" \
  --look "$LOOK" \
  --users "$HERE/mock_users.json" \
  --auth off --dev-role "${ROLE:-admin}" --dev-kind "${KIND:-computer}" \
  --requests "${XDG_RUNTIME_DIR:-/tmp}/lab-live-preview-requests.json" \
  --simulate-actions \
  --dev-reload
