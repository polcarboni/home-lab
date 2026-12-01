#!/usr/bin/env bash
# Run the translate backend ON THE PI by hand (testing), with the real Jetson API.
# Listens on 127.0.0.1:8095 on the Pi only. To use the page from the laptop:
#   laptop terminal 1:  ssh -N -L 8095:127.0.0.1:8095 raspberrypi
#   laptop terminal 2:  ~/website/scripts/website-preview.sh   → http://localhost:8081/translate/
#
#   dev/serve.sh                                 # languages de,it (as allowed on the Jetson)
#   TRANSLATE_LANGUAGES=de dev/serve.sh
set -euo pipefail
cd "$(dirname "$0")/.."
VENV="${VENV:-$HOME/.venv/translate-web}"
DATA="${XDG_RUNTIME_DIR:?log in with ssh}/translate-web"   # in RAM, private, gone at reboot

[[ -r /etc/translator-api/url ]] || { echo "No /etc/translator-api/url: run ansible translator-api.yml" >&2; exit 1; }
export TRANSLATE_LANGUAGES="${TRANSLATE_LANGUAGES:-de,it}"
export TRANSLATE_RESULTS_DIR="$DATA/results"
TRANSLATE_JETSON_URL="$(cat /etc/translator-api/url)"
export TRANSLATE_JETSON_URL

echo "translate backend on 127.0.0.1:8095 → Jetson $TRANSLATE_JETSON_URL"
echo "results (videos): $TRANSLATE_RESULTS_DIR, deleted after 30 min"
# The key file is root-only: sudo reads it once and hands it over through a pipe
# (<(...)): never written to disk, never shown, not in the environment.
sudo -v
TRANSLATE_JETSON_KEY_FILE=<(sudo -n cat /etc/translator-api/key) \
  exec "$VENV/bin/uvicorn" app.main:create_app --factory --host 127.0.0.1 --port 8095
