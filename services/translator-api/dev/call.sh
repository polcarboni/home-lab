#!/usr/bin/env bash
# Call the API started by dev/serve.sh: adds the key and the address for you.
#
#   dev/call.sh POST /v1/jobs '{"video_id":"dQw4w9WgXcQ","target":"de","client":"anna"}'
#   dev/call.sh GET  /v1/jobs/last                     # "last" = id of the last job created
#   dev/call.sh GET  /v1/jobs/last/files/video.mp4 -o video.mp4
#   dev/call.sh DELETE /v1/jobs/last
#   dev/call.sh GET  /v1/health --nokey                # without the key: expect 401
#
# Extra arguments go to curl unchanged. The HTTP status is printed at the end.
set -euo pipefail
umask 077

STATE="${XDG_RUNTIME_DIR:?not set}/tr-dev"
[[ -f "$STATE/auth-header" ]] || { echo "no key: start dev/serve.sh first" >&2; exit 1; }
[[ $# -ge 2 ]] || { sed -n '2,10p' "$0" >&2; exit 1; }

METHOD="$1"; URL_PATH="$2"; shift 2

# Replace the path part "last" with the saved job id.
if [[ "$URL_PATH" =~ ^(.*/)last(/.*)?$ ]]; then
  [[ -f "$STATE/last" ]] || { echo "no job created yet" >&2; exit 1; }
  URL_PATH="${BASH_REMATCH[1]}$(cat "$STATE/last")${BASH_REMATCH[2]}"
fi

ARGS=(-sS -X "$METHOD" -w '\n[HTTP %{http_code}]\n')
# A JSON body as the next argument
if [[ $# -gt 0 && "$1" == \{* ]]; then
  ARGS+=(-H 'Content-Type: application/json' --data "$1"); shift
fi
# --nokey: leave the key out (to check that it's refused)
if [[ $# -gt 0 && "$1" == --nokey ]]; then
  shift
else
  ARGS+=(-H "@$STATE/auth-header")
fi

URL="http://127.0.0.1:$(cat "$STATE/port")$URL_PATH"
OUT="$(curl "${ARGS[@]}" "$@" "$URL")"
echo "$OUT"

# Remember the id of a new job for "last"
if [[ "$METHOD" == POST && "$URL_PATH" == /v1/jobs ]]; then
  ID="$(head -n 1 <<<"$OUT" | python3 -c 'import sys, json; print(json.load(sys.stdin).get("id", ""))' 2>/dev/null || true)"
  [[ -n "$ID" ]] && echo "$ID" > "$STATE/last"
fi
exit 0
