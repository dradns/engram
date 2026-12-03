#!/usr/bin/env bash
# M1 — build an .apkg from the restored Anki snapshot.
#
#   ./02_build_apkg.sh                 # collection + every media file present in MEDIA_DIR
#   NO_MEDIA=1 ./02_build_apkg.sh      # collection only (fast; dry-run import checks counts)
#   MEDIA_LIMIT=200 ./02_build_apkg.sh # collection + first 200 media files (subset PoC)
#
# The snapshot is already the Anki schema-18 layout, so the package is built in
# the *modern* .apkg layout: note types, templates, decks and deck configs go in
# as the original protobuf blobs and Engram's reader decodes them exactly as it
# decodes a package written by Anki itself. Nothing is re-modelled on this side.
#
# Output (outside the repo, so no large artifact lands in git):
#   $WORKDIR/build/lang_anki_poc.apkg
#   $WORKDIR/build/build-report.json

set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
# shellcheck source=common.sh
source "$here/common.sh"

STAGING="$WORKDIR/staging"
OUT_DIR="$WORKDIR/build"
PKG="${PKG:-$OUT_DIR/lang_anki_poc.apkg}"
mkdir -p "$STAGING" "$OUT_DIR"
rm -f "$STAGING"/*.csv "$STAGING"/export.sql

# psql \copy keeps bytea in hex so the Python builder can rebuild the BLOBs.
cat >"$STAGING/export.sql" <<SQL
\copy (select id, crt, mod, scm, ver, dty, usn, ls, conf, models, decks, dconf, tags from anki_compat.col) to '$STAGING/col.csv' with (format csv, header true)
\copy (select id, name, mtime_secs, usn, encode(config,'hex') as config_hex from anki_compat.notetypes) to '$STAGING/notetypes.csv' with (format csv, header true)
\copy (select ntid, ord, name, encode(config,'hex') as config_hex from anki_compat.fields) to '$STAGING/fields.csv' with (format csv, header true)
\copy (select ntid, ord, name, mtime_secs, usn, encode(config,'hex') as config_hex from anki_compat.templates) to '$STAGING/templates.csv' with (format csv, header true)
\copy (select id, name, mtime_secs, usn, encode(common,'hex') as common_hex, encode(kind,'hex') as kind_hex from anki_compat.decks) to '$STAGING/decks.csv' with (format csv, header true)
\copy (select id, name, mtime_secs, usn, encode(config,'hex') as config_hex from anki_compat.deck_config) to '$STAGING/deck_config.csv' with (format csv, header true)
\copy (select id, guid, mid, mod, usn, tags, flds, sfld, csum, flags, data from anki_compat.notes) to '$STAGING/notes.csv' with (format csv, header true)
\copy (select id, nid, did, ord, mod, usn, type, queue, due, ivl, factor, reps, lapses, "left", odue, odid, flags, data from anki_compat.cards) to '$STAGING/cards.csv' with (format csv, header true)
\copy (select id, cid, usn, ease, ivl, "lastIvl" as lastivl, factor, "time", type from anki_compat.revlog) to '$STAGING/revlog.csv' with (format csv, header true)
\copy (select usn, oid, type from anki_compat.graves) to '$STAGING/graves.csv' with (format csv, header true)
\copy (select key, usn, mtime_secs, encode(val,'hex') as val_hex from anki_compat.config) to '$STAGING/config.csv' with (format csv, header true)
\copy (select tag, usn, collapsed, encode(config,'hex') as config_hex from anki_compat.tags) to '$STAGING/tags.csv' with (format csv, header true)
SQL
psql_src -q -f "$STAGING/export.sql"
echo "exported staging CSVs to $STAGING"

args=(--staging "$STAGING" --out "$PKG" --report "$OUT_DIR/build-report.json")
if [[ "${NO_MEDIA:-0}" == "1" ]]; then
  args+=(--no-media)
else
  # Only names the collection's media index knows; this drops AppleDouble junk
  # and the 1 584 orphaned stroke GIFs that exist on disk but are not indexed.
  psql_src -At -c "select fname from anki_compat.media_index order by fname" >"$STAGING/media_names.txt"
  if [[ -n "${MEDIA_LIMIT:-}" ]]; then
    head -n "$MEDIA_LIMIT" "$STAGING/media_names.txt" >"$STAGING/media_names.limited.txt"
    mv "$STAGING/media_names.limited.txt" "$STAGING/media_names.txt"
  fi
  args+=(--media-dir "$MEDIA_DIR" --media-list "$STAGING/media_names.txt")
fi

python3 "$here/build_apkg.py" "${args[@]}"
echo
echo "package: $PKG ($(du -h "$PKG" | cut -f1))"
