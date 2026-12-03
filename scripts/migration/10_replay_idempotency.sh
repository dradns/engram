#!/usr/bin/env bash
# M2.6 — re-import replay: prove the import is idempotent on a clean database.
#
#   ./10_replay_idempotency.sh
#
# Runs the same package twice into the same Engram deck and fails on any of:
#
#   * a created note, card, media content or review on the second pass
#     (notes_updated == notes and reviews_skipped == reviews are the expected
#     counters of an in-place re-import),
#   * a changed note type identity: the library must keep the same rows, the same
#     ids and the same note counts, and `note_types_pruned` must stay 0,
#   * a reconciliation gap from 08_reconcile.sh.
#
# The database must be empty (a fresh ENGRAM_DB) and Engram must already run
# against it, because the replay recreates the very state the first import
# repairs. For the hardened replay this was:
#
#   ENGRAM_DB=engram_hardened ENGRAM_PORT=8082 WORKDIR=/tmp/engram-migration/poc-hardened \
#   NATIVE=1 ./01_start_engram.sh
#   ENGRAM_DB=engram_hardened ENGRAM_PORT=8082 WORKDIR=/tmp/engram-migration/poc-hardened \
#   PKG=.../lang_anki_poc.apkg ./10_replay_idempotency.sh
#
# Override ALLOW_NON_EMPTY=1 to replay into a database that already holds a deck
# (the script then imports into a new deck instead of asserting the empty state).

set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
# shellcheck source=common.sh
source "$here/common.sh"
# shellcheck source=engram_auth.sh
source "$here/engram_auth.sh"

out="${REPLAY_DIR:-$WORKDIR/replay}"
mkdir -p "$out"
PKG="${PKG:-$WORKDIR/build/lang_anki_poc.apkg}"
[[ -f "$PKG" ]] || { echo "package not found: $PKG (run 02_build_apkg.sh)" >&2; exit 1; }

if [[ "${ALLOW_NON_EMPTY:-0}" != "1" ]]; then
  decks=$(psql_engram -Atc "select count(*) from decks")
  if [[ "$decks" != "0" ]]; then
    echo "database $ENGRAM_DB already holds $decks deck(s); the replay expects an empty one." >&2
    echo "point ENGRAM_DB at a fresh database (01_start_engram.sh creates it) or set ALLOW_NON_EMPTY=1." >&2
    exit 1
  fi
fi

echo "== first import =="
PKG="$PKG" TARGET=new_deck "$here/04_import.sh" | tee "$out/import-1.txt"
cp "$WORKDIR/import-report.json" "$out/import-report-1.json"

deck=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["deck_id"])' "$out/import-report-1.json")
psql_engram -At -F $'\t' -c "select id, name, coalesce(config_json::jsonb -> 'anki_origin' ->> 'notetype_id', '') from note_types order by id" \
  >"$out/note-types-before.tsv"
echo "deck: $deck"
echo "note types after the first import: $(wc -l <"$out/note-types-before.tsv" | tr -d ' ')"

echo
echo "== re-import into the same deck =="
PKG="$PKG" TARGET="into_deck:$deck" "$here/04_import.sh" | tee "$out/import-2.txt"
cp "$WORKDIR/import-report.json" "$out/import-report-2.json"
psql_engram -At -F $'\t' -c "select id, name, coalesce(config_json::jsonb -> 'anki_origin' ->> 'notetype_id', '') from note_types order by id" \
  >"$out/note-types-after.tsv"

echo
echo "== idempotency assertions =="
python3 - "$out/import-report-1.json" "$out/import-report-2.json" "$out/note-types-before.tsv" "$out/note-types-after.tsv" <<'PY'
import json
import sys

first = json.load(open(sys.argv[1]))
second = json.load(open(sys.argv[2]))
before = open(sys.argv[3], encoding="utf-8").read().splitlines()
after = open(sys.argv[4], encoding="utf-8").read().splitlines()

failures = []

expected_zero = {
    "notes_created": 0,
    "cards_created": 0,
    "media_new": 0,
    "reviews_applied": 0,
    "cards_removed": 0,
    "note_types_pruned": 0,
}
for field, want in expected_zero.items():
    got = second.get(field, 0)
    print(f"  {field:18} {got}")
    if got != want:
        failures.append(f"{field} = {got}, want {want}")

print(f"  notes_updated      {second.get('notes_updated')} (expected to equal notes_created of the first pass: {first.get('notes_created')})")
if second.get("notes_updated") != first.get("notes_created"):
    failures.append("re-import did not update every note in place")
print(f"  reviews_skipped    {second.get('reviews_skipped')} (expected {first.get('reviews_applied')})")
if second.get("reviews_skipped") != first.get("reviews_applied"):
    failures.append("re-import did not skip the already-imported reviews")

if second.get("deck_id") != first.get("deck_id"):
    failures.append("re-import targeted a different deck")

if before != after:
    failures.append("note type rows changed across the re-import")
    for line in sorted(set(before) ^ set(after)):
        print(f"  changed note type: {line}")
else:
    print(f"  note types         stable ({len(after)} rows, same ids, names and origins)")

print()
if failures:
    print("idempotency: FAILED")
    for failure in failures:
        print(f"  - {failure}")
    raise SystemExit(1)
print("idempotency: OK — the second import changed no row and no note type")
PY

echo
echo "== reconciliation with both import reports =="
IMPORT_REPORTS="first=$out/import-report-1.json reimport=$out/import-report-2.json" "$here/08_reconcile.sh"
mkdir -p "$out"
cp "$WORKDIR/reconcile/reconciliation.json" "$out/" 2>/dev/null || true
cp "$WORKDIR/reconcile/reconciliation.md" "$out/" 2>/dev/null || true
cp "$WORKDIR/reconcile/deck-map.json" "$out/" 2>/dev/null || true

echo
echo "replay artifacts: $out"
