#!/usr/bin/env bash
# M0.3 (optional) — copy media bytes from the server.
#
#   ./03_fetch_media.sh
#
# Strictly read-only: rsync reads the media directory and writes only into the
# local MEDIA_DIR. It copies the files the collection's media index knows
# (40 210 names, ~3.3 GiB), not the whole server directory: on the server
# 1 584 more GIFs (13.2 GB of handwriting stroke frames) exist that no card
# references and the media index does not list.
#
# This is the only script that touches the server. Skip it and the import still
# works with `skip_missing_media=1`; the parity report then counts the missing
# bytes instead of verifying them.

set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
# shellcheck source=common.sh
source "$here/common.sh"

mkdir -p "$MEDIA_DIR"
psql_src -At -c "select fname from anki_compat.media_index order by fname" >"$WORKDIR/media_names.txt"
echo "fetching $(wc -l <"$WORKDIR/media_names.txt") files from $MEDIA_SRC → $MEDIA_DIR"
rsync -a --stats --files-from="$WORKDIR/media_names.txt" "$MEDIA_SRC" "$MEDIA_DIR/"

echo
echo "local media: $(find "$MEDIA_DIR" -type f ! -name '._*' | wc -l | tr -d ' ') files, $(du -sh "$MEDIA_DIR" | cut -f1)"
