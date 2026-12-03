#!/usr/bin/env bash
# M2.4 — deterministic reconciliation of the import against the snapshot.
#
#   ./08_reconcile.sh
#
# Runs one query per fact on each side and the row-level comparisons behind
# docs/MIGRATION_POC.md §reconciliation. The report is a pure function of the two
# databases and the import reports: no timestamps, sorted lists, sorted JSON keys,
# so two runs produce the same bytes. Exit status 1 means an unexplained gap (a
# duplicate, a missing row, a changed note type identity) that the mapping does not
# document.
#
# Inputs (all under $WORKDIR, produced by the other scripts):
#   source.json, engram.json        — fact files from sql/reconcile_*.sql
#   import-report*.json             — the import and re-import reports (§9 replay)
# Override IMPORT_REPORTS to point at other files; the labels are report:path.

set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
# shellcheck source=common.sh
source "$here/common.sh"

out="${RECONCILE_DIR:-$WORKDIR/reconcile}"
mkdir -p "$out"

psql_src -At -f "$here/sql/reconcile_source.sql" >"$out/source.json"
psql_engram -At -f "$here/sql/reconcile_engram.sql" >"$out/engram.json"

psql_src -At -F $'\t' -f "$here/sql/reconcile_source_cards.sql" >"$out/source-cards.tsv"
psql_engram -At -F $'\t' -f "$here/sql/reconcile_engram_cards.sql" >"$out/engram-cards.tsv"
psql_src -At -F $'\t' -f "$here/sql/reconcile_source_revlog.sql" >"$out/source-revlog.tsv"
psql_engram -At -F $'\t' -f "$here/sql/reconcile_engram_reviews.sql" >"$out/engram-reviews.tsv"
psql_src -At -F $'\t' -f "$here/sql/reconcile_source_states.sql" >"$out/source-states.tsv"
psql_engram -At -F $'\t' -f "$here/sql/reconcile_engram_states.sql" >"$out/engram-states.tsv"
psql_src -At -F $'\t' -f "$here/sql/reconcile_source_media.sql" >"$out/source-media.tsv"
psql_engram -At -F $'\t' -f "$here/sql/reconcile_engram_media.sql" >"$out/engram-media.tsv"

reports=()
if [[ -n "${IMPORT_REPORTS:-}" ]]; then
  IFS=' ' read -r -a pairs <<<"$IMPORT_REPORTS"
  for pair in "${pairs[@]}"; do reports+=(--import-report "$pair"); done
else
  # Replay convention: 04_import.sh always writes import-report.json (the latest pass); a replay
  # saves the first pass as import-report-1.json and the second as import-report-reimport.json.
  first="$WORKDIR/import-report.json"
  [[ -f "$WORKDIR/import-report-1.json" ]] && first="$WORKDIR/import-report-1.json"
  [[ -f "$first" ]] && reports+=(--import-report "first=$first")
  [[ -f "$WORKDIR/import-report-reimport.json" ]] && reports+=(--import-report "reimport=$WORKDIR/import-report-reimport.json")
fi

python3 "$here/reconcile.py" \
  --source-json "$out/source.json" \
  --engram-json "$out/engram.json" \
  --source-cards "$out/source-cards.tsv" \
  --engram-cards "$out/engram-cards.tsv" \
  --source-revlog "$out/source-revlog.tsv" \
  --engram-reviews "$out/engram-reviews.tsv" \
  --source-states "$out/source-states.tsv" \
  --engram-states "$out/engram-states.tsv" \
  --source-media "$out/source-media.tsv" \
  --engram-media "$out/engram-media.tsv" \
  "${reports[@]}" \
  --json-out "$out/reconciliation.json" \
  --markdown-out "$out/reconciliation.md" \
  --deck-map-out "$out/deck-map.json" \
  | tee "$out/reconcile-summary.txt"

echo "reconciliation files: $out"
