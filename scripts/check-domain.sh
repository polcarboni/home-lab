#!/usr/bin/env bash
# check-domain.sh — check whether domain names are already registered.
# Asks the official registries over RDAP (the modern replacement for WHOIS).
# Read-only: it only sends lookups, it registers nothing.
#
# Usage:
#   scripts/check-domain.sh name1 name2 ...            # checks .com .net .dev
#   TLDS="com dev" scripts/check-domain.sh name1 ...   # choose the endings
#   scripts/check-domain.sh example.org                # a full name is checked as-is
#
# Result per name:
#   available  registry says "not found" (HTTP 404): nobody owns it
#   taken      registry returned a record (HTTP 200)
#   unknown    other answer (rate limit, timeout, unsupported ending): retry later
#
# "available" is not a 100% guarantee: some names are reserved or sold at a
# premium price. Confirm in the registrar (e.g. Cloudflare dashboard) before buying.

set -euo pipefail

TLDS="${TLDS:-com net dev}"

usage() { sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }

[ $# -eq 0 ] && usage 1
case "$1" in -h|--help) usage 0 ;; esac
command -v curl >/dev/null 2>&1 || { echo "error: curl is required" >&2; exit 1; }

# Registry RDAP endpoints for the common endings; anything else goes through
# rdap.org, which redirects to the right registry (but rate-limits quickly).
rdap_url() {
  local domain="$1" tld="${1##*.}"
  case "$tld" in
    com|net) echo "https://rdap.verisign.com/$tld/v1/domain/$domain" ;;
    dev|app|page) echo "https://pubapi.registry.google/rdap/domain/$domain" ;;
    *) echo "https://rdap.org/domain/$domain" ;;
  esac
}

check() {
  local domain code status
  domain="$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]')"
  code="$(curl -s -L -o /dev/null -w '%{http_code}' --max-time 10 "$(rdap_url "$domain")" || true)"
  case "$code" in
    404) status="available" ;;
    200) status="taken" ;;
    429) status="unknown (rate limited, retry later)" ;;
    000) status="unknown (no answer / timeout)" ;;
    *)   status="unknown (HTTP $code)" ;;
  esac
  printf '%-30s %s\n' "$domain" "$status"
}

for name in "$@"; do
  if [[ "$name" == *.* ]]; then
    check "$name"
  else
    for tld in $TLDS; do
      check "$name.$tld"
    done
  fi
done
