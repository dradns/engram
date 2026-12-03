#!/usr/bin/env bash
# M2.3 — REST read + one review submit, and MCP read + one review submit.
#
#   ./06_api_mcp_smoke.sh
#
# Uses the API key from 04_import.sh (creating one if needed) and prints the
# request/response pairs. Exit 1 if any step fails. This is the "review API/UI
# and MCP at least read + one review" check; the UI itself is the same session
# API plus the Svelte app served on the same port.

set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
# shellcheck source=common.sh
source "$here/common.sh"
# shellcheck source=engram_auth.sh
source "$here/engram_auth.sh"

export ENGRAM_API_KEY
ENGRAM_API_KEY=$(ensure_api_key)
export ENGRAM_URL

python3 "$here/smoke.py" | tee "$WORKDIR/smoke-report.txt"
