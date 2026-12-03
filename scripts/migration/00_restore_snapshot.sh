#!/usr/bin/env bash
# M0.1 — restore the read-only production Anki dump into a local PostgreSQL
# database. Nothing is written back to the server.
#
#   ./00_restore_snapshot.sh            # create the database if missing
#   FORCE=1 ./00_restore_snapshot.sh    # drop and restore it again
#
# Source: PostgreSQL custom-format dump of `lang_anki` (schema `anki_compat`,
# the schema-18 Anki layout). After the restore it prints the row counts the
# M2 parity report compares against Engram.

set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
# shellcheck source=common.sh
source "$here/common.sh"

if [[ ! -f "$DUMP" ]]; then
  echo "dump not found: $DUMP" >&2
  exit 1
fi

exists=$(psql -X -d postgres -Atc "select 1 from pg_database where datname = '$SRC_DB'")
if [[ -n "$exists" && "${FORCE:-0}" != "1" ]]; then
  echo "database $SRC_DB already exists; set FORCE=1 to recreate it"
else
  psql -X -d postgres -c "DROP DATABASE IF EXISTS \"$SRC_DB\"" >/dev/null
  psql -X -d postgres -c "CREATE DATABASE \"$SRC_DB\"" >/dev/null
  echo "restoring $DUMP → $SRC_DB"
  # The dump was taken by PostgreSQL 16; a newer pg_restore may emit
  # `SET transaction_timeout`, which the server ignores with a warning.
  pg_restore -d "$SRC_DB" --no-owner --no-privileges "$DUMP" 2>&1 | grep -v "transaction_timeout" || true
fi

echo
psql_src -c "
select 'notes' as table_name, count(*) from anki_compat.notes
union all select 'cards', count(*) from anki_compat.cards
union all select 'decks', count(*) from anki_compat.decks
union all select 'notetypes', count(*) from anki_compat.notetypes
union all select 'templates', count(*) from anki_compat.templates
union all select 'fields', count(*) from anki_compat.fields
union all select 'revlog', count(*) from anki_compat.revlog
union all select 'graves', count(*) from anki_compat.graves
union all select 'media_index', count(*) from anki_compat.media_index
union all select 'tags', count(*) from anki_compat.tags
order by 1;"
