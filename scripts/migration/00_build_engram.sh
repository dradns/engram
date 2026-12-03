#!/usr/bin/env bash
# M0.2a — build Engram from this hardfork so a local run uses the migration fixes.
#
#   ./00_build_engram.sh
#
# The Docker image `nite07/engram:latest` (v0.4.0) is the published upstream build
# and does not contain the M2.3 hardening in this branch (note type identity).
# Replaying the import against a patched server therefore needs a binary built
# from this checkout. The binary is statically linked, so it can run next to the
# PostgreSQL instance directly (NATIVE=1 01_start_engram.sh).
#
# Requirements: Go 1.27+ on PATH and a built frontend (`frontend/dist`, which is
# go:embed-ed). `npm --prefix frontend ci && npm --prefix frontend run build`
# produces it; the script skips the npm build when the directory already exists.

set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
repo=$(cd "$here/../.." && pwd -P)
# shellcheck source=common.sh
source "$here/common.sh"

bin="${ENGRAM_BIN:-$WORKDIR/build/engram}"
mkdir -p "$(dirname "$bin")"

if [[ ! -f "$repo/frontend/dist/index.html" ]]; then
  echo "frontend/dist is missing; building the SPA first (needs npm)"
  npm --prefix "$repo/frontend" ci --no-audit --no-fund
  npm --prefix "$repo/frontend" run build
fi

echo "building $bin from $repo (version ${ENGRAM_VERSION:-dev-migration})"
(
  cd "$repo"
  CGO_ENABLED=0 go build -trimpath \
    -ldflags "-s -w -X main.version=${ENGRAM_VERSION:-dev-migration}" \
    -o "$bin" ./cmd/engram
)
"$bin" version
echo "binary: $bin"
