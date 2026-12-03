#!/usr/bin/env bash
# M2.1 — import the built package into Engram through the REST API.
#
#   ./04_import.sh                 # real import (creates the Engram deck)
#   DRY_RUN=1 ./04_import.sh       # parse + count, write nothing
#   TARGET=into_deck:<public_id> ./04_import.sh   # re-import into the deck already created
#
# Progress: this is a single multipart POST, so "progress" is the transfer
# progress bar plus the per-phase timings curl prints; Engram returns the full
# import report as one JSON body (notes/cards/media/progress counters).
#
# include_progress=1 asks Engram to import Anki's scheduling state and review
# log (FSRS derivation happens server-side). skip_missing_media=1 keeps the
# default failure rule away from a subset run; with a full media package the
# counter stays 0.

set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
# shellcheck source=common.sh
source "$here/common.sh"
# shellcheck source=engram_auth.sh
source "$here/engram_auth.sh"

PKG="${PKG:-$WORKDIR/build/lang_anki_poc.apkg}"
[[ -f "$PKG" ]] || { echo "package not found: $PKG (run 02_build_apkg.sh)" >&2; exit 1; }

target="${TARGET:-new_deck}"
fields=(-F "target=$target" -F "include_progress=1" -F "on_conflict=update" -F "skip_missing_media=1")
if [[ "${DRY_RUN:-0}" == "1" ]]; then
  fields+=(-F "dry_run=1")
  echo "dry run: Engram parses the package and reports counts without writing"
fi

echo "importing $(du -h "$PKG" | cut -f1) from $PKG (target=$target)"
set +e
code=$(curl -sS --progress-bar \
  -H "Authorization: Bearer $(ensure_api_key)" \
  -o "$WORKDIR/import-report.json" -w '%{http_code} %{time_total} %{size_upload}' \
  -X POST "$ENGRAM_URL/api/v1/decks/import" "${fields[@]}" -F "file=@$PKG")
rc=$?
set -e
[[ $rc -eq 0 ]] || { echo "curl failed ($rc)" >&2; exit 1; }
read -r http seconds uploaded <<<"$code"
echo "HTTP $http in ${seconds}s, uploaded $uploaded bytes"

python3 - "$WORKDIR/import-report.json" <<'PY'
import json, sys
report = json.load(open(sys.argv[1]))
if "error" in report:
    print("import refused:", json.dumps(report, indent=2))
    raise SystemExit(1)
keys = ["target","dry_run","deck_id","notes_created","notes_updated","notes_skipped",
        "cards_created","cards_skipped","media_new","media_missing","progress_applied",
        "progress_skipped","states_skipped","reviews_applied","reviews_skipped",
        "reviews_discarded","progress_discarded","answer_specs_missing","preset_mode"]
for k in keys:
    if k in report:
        print(f"  {k:22} {report[k]}")
missing = report.get("missing_media") or []
if missing:
    print(f"  missing media names: {len(missing)} (first: {missing[:3]})")
PY
