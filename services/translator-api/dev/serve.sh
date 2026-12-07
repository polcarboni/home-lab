#!/usr/bin/env bash
# Start the translator API on the laptop with the FAKE translator, for testing by hand.
#
#   dev/serve.sh                          # defaults below
#   FAKE_MODE=hang dev/serve.sh           # any setting can be changed like this
#   PORT=8002 dev/serve.sh
#
# A new random key is made at every start and saved where dev/call.sh finds it:
# $XDG_RUNTIME_DIR/tr-dev/ (/run/user/<uid>/: only you can read it, emptied at logout).
# Nothing is written to git or to the shell history.
set -euo pipefail

cd "$(dirname "$0")/.."                     # services/translator-api
STATE="${XDG_RUNTIME_DIR:?not set: log in normally}/tr-dev"
VENV="${VENV:-$HOME/.venv/translator-api}"
PORT="${PORT:-8000}"

umask 077                                   # new files: only you can read them
mkdir -p "$STATE/data"

KEY="$(openssl rand -hex 32)"
# A curl header file (curl -H @file): the key never appears on a command line.
printf 'Authorization: Bearer %s\n' "$KEY" > "$STATE/auth-header"
echo "$PORT" > "$STATE/port"
rm -f "$STATE/last"

echo "translator-api (fake translator) on http://127.0.0.1:$PORT"
echo "data: $STATE/data   log: $STATE/data/logs/translator-api.log"
echo "use dev/call.sh in another terminal; Ctrl+C to stop"
echo

export TRANSLATOR_API_KEY="$KEY"
export TRANSLATOR_LANGUAGES="${TRANSLATOR_LANGUAGES:-de,it}"
export TRANSLATOR_CMD="${TRANSLATOR_CMD:-python3 tests/fake_translator.py}"
export TRANSLATOR_DATA_DIR="$STATE/data"
export FAKE_DATA_DIR="$STATE/data"
export FAKE_SECONDS="${FAKE_SECONDS:-30}"
exec "$VENV/bin/uvicorn" app.main:create_app --factory --host 127.0.0.1 --port "$PORT"
