#!/usr/bin/env bash
# M2.5 — media reconciliation and policy report (read-only).
#
#   ./09_media_policy.sh
#
# Reconciles the three name sets (collection media index, server directory,
# Engram media_names), the content-addressed bytes and the orphan marking, and
# writes the policy decision for the two media leftovers of the PoC:
#
#   * 677 contents no card references (Engram deletes them after the grace
#     period; the report lists them and proves this scan agrees with the mark),
#   * 1 584 stroke GIFs the server directory holds outside the collection
#     (not packed, not reachable from a card).
#
# Nothing is deleted, moved or re-uploaded. Deleting anything requires an
# explicit human confirmation, which this script never asks for or performs.

set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
# shellcheck source=common.sh
source "$here/common.sh"

out="${MEDIA_REPORT_DIR:-$WORKDIR/media}"
mkdir -p "$out"

psql_src -At -F $'\t' -f "$here/sql/reconcile_source_media.sql" >"$out/source-media.tsv"
psql_engram -At -F $'\t' -f "$here/sql/reconcile_engram_media.sql" >"$out/engram-media.tsv"
psql_src -At -F $'\t' -f "$here/sql/media_source_refs.sql" >"$out/source-fields.jsonl"
psql_engram -At -F $'\t' -f "$here/sql/media_notetype_css.sql" >"$out/engram-note-types.jsonl"

server_manifest="${MEDIA_MANIFEST}"
if [[ ! -s "$server_manifest" ]]; then
  echo "server media manifest missing: $server_manifest" >&2
  echo "03_fetch_media.sh writes it; without it the outside-collection section is skipped" >&2
  exit 1
fi

python3 "$here/media_policy.py" \
  --source-media "$out/source-media.tsv" \
  --server-manifest "$server_manifest" \
  --engram-media "$out/engram-media.tsv" \
  --source-fields "$out/source-fields.jsonl" \
  --engram-note-types "$out/engram-note-types.jsonl" \
  --json-out "$out/media-policy.json" \
  --markdown-out "$out/media-policy.md"
echo "media report files: $out"
