#!/usr/bin/env bash
# build-caddy.sh — build Caddy with the Cloudflare DNS plugin for the Pi (ADR 0016).
# Runs on the laptop, inside Caddy's official "builder" Docker image (xcaddy +
# Go), so Go is not installed on the laptop. Output: a Linux arm64 binary that
# ansible/lab-site.yml copies to the Pi.
#
# Usage:
#   scripts/build-caddy.sh CADDY_VERSION CLOUDFLARE_PLUGIN_VERSION
#   scripts/build-caddy.sh 2.11.9 0.2.4
# The versions must match caddy_version / caddy_cloudflare_version in
# ansible/group_vars/lab_site.yml (the playbook looks for this exact file name).
#
# Result in ~/.cache/home-lab/caddy/ (outside the repo, never committed):
#   caddy-<ver>-cf<plugin>-linux-arm64          the binary
#   caddy-<ver>-cf<plugin>-linux-arm64.sha256   its checksum (shown again by the playbook)
#
# Downloads: the Docker image caddy:<ver>-builder, and the Go source of Caddy
# and the plugin at exactly these versions (Go checks them against its public
# checksum database).

set -euo pipefail

if [ $# -ne 2 ]; then
  echo "usage: $0 CADDY_VERSION CLOUDFLARE_PLUGIN_VERSION   (e.g. 2.11.9 0.2.4)" >&2
  exit 2
fi
caddy="$1"; cf="$2"
out="$HOME/.cache/home-lab/caddy"
name="caddy-${caddy}-cf${cf}-linux-arm64"
mkdir -p "$out"

# Run as you (not root), so the binary belongs to you; Go's caches go to /tmp
# inside the throw-away container.
# XCADDY_SETCAP=0: the builder image would add the "bind low ports" file
# capability (setcap), which needs root and fails here. Not needed: the
# systemd unit grants it (AmbientCapabilities=CAP_NET_BIND_SERVICE).
docker run --rm \
  --user "$(id -u):$(id -g)" \
  -e HOME=/tmp -e GOPATH=/tmp/go -e GOCACHE=/tmp/go-cache \
  -e XCADDY_SETCAP=0 \
  -e GOOS=linux -e GOARCH=arm64 -e CGO_ENABLED=0 \
  -v "$out":/out \
  "caddy:${caddy}-builder" \
  xcaddy build "v${caddy}" \
    --with "github.com/caddy-dns/cloudflare@v${cf}" \
    --output "/out/${name}"

(cd "$out" && sha256sum "$name" > "$name.sha256")
echo
echo "Built: $out/$name"
file "$out/$name" 2>/dev/null || true
cat "$out/$name.sha256"
