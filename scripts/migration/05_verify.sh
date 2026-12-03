#!/usr/bin/env bash
# M2.2 — parity check between the Anki snapshot and Engram.
#
#   ./05_verify.sh
#
# Runs one SQL query on each side, then verify_report.py prints the table used in
# docs/MIGRATION_POC.md. Additionally compares the media side:
#   * the Anki filename set (media_index) with Engram's media_names;
#   * a byte-level sha256 set of the local media files with Engram's media table
#     (Engram stores media content-addressed, so duplicates collapse into one
#     row and one file).
#
# Exit status 1 means an unexplained count gap.

set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
# shellcheck source=common.sh
source "$here/common.sh"

psql_src -At -f "$here/sql/source_counts.sql" >"$WORKDIR/source.json"
psql_engram -At -f "$here/sql/engram_counts.sql" >"$WORKDIR/engram.json"
# Per-card states, so the sample due/ivl comparison can join on the Anki GUID
# (external_ref) without a cross-database query.
# external_ref carries the "anki:" prefix the importer adds; strip it to join on the raw GUID.
psql_engram -At -F $'\t' -c "select regexp_replace(n.external_ref, '^anki:', ''), cs.state, cs.due_at, cs.scheduled_days,
    cs.reps, cs.lapses, cs.stability, cs.difficulty
  from card_states cs join cards c on c.id = cs.card_id join notes n on n.id = c.note_id
  where n.external_ref is not null order by n.external_ref" >"$WORKDIR/engram-states.tsv"

[[ -f "$WORKDIR/import-report.json" ]] || echo '{}' >"$WORKDIR/import-report.json"

python3 "$here/verify_report.py" \
  "$WORKDIR/source.json" "$WORKDIR/engram.json" "$WORKDIR/import-report.json" \
  "$WORKDIR/engram-states.tsv" \
  | tee "$WORKDIR/parity-report.txt"

echo
echo "== media names: Anki media_index vs Engram media_names =="
psql_src -At -c "select fname from anki_compat.media_index order by 1" | LC_ALL=C sort >"$WORKDIR/src-media-names.txt"
psql_engram -At -c "select name from media_names order by 1" | LC_ALL=C sort >"$WORKDIR/engram-media-names.txt"
echo "  anki names:   $(wc -l <"$WORKDIR/src-media-names.txt" | tr -d ' ')"
echo "  engram names: $(wc -l <"$WORKDIR/engram-media-names.txt" | tr -d ' ')"
echo "  missing in engram: $(comm -23 "$WORKDIR/src-media-names.txt" "$WORKDIR/engram-media-names.txt" | wc -l | tr -d ' ')"
echo "  extra in engram:   $(comm -13 "$WORKDIR/src-media-names.txt" "$WORKDIR/engram-media-names.txt" | wc -l | tr -d ' ')"

psql_engram -c "select count(*) as media_rows,
    count(*) filter (where orphaned_at is not null) as orphan_marked,
    coalesce(sum(bytes), 0) as bytes from media;"
echo "  (orphan-marked = unreferenced by any note; reclamation deletes them after the 7-day grace)"

echo
if [[ -z "$(find "$MEDIA_DIR" -type f -maxdepth 1 2>/dev/null | head -1)" ]]; then
  echo "== media bytes: skipped (no files in $MEDIA_DIR; run 03_fetch_media.sh) =="
  exit 0
fi
echo "== media bytes: local files vs Engram media table (sha256) =="
psql_engram -At -F $'\t' -c "select sha256, bytes from media" >"$WORKDIR/engram-media.tsv"
python3 "$here/media_verify.py" "$MEDIA_DIR" "$WORKDIR/engram-media.tsv" | tee "$WORKDIR/media-report.txt"
