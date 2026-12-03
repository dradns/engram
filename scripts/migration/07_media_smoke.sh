#!/usr/bin/env bash
# M2.5 — media read path: the bytes Engram serves must equal the bytes on disk.
#
#   ./07_media_smoke.sh
#
# Restriction worth knowing: GET /media/<sha256> answers only a signed-in browser
# session. An API key gets 303 → /login. So this check signs in with the same
# JSON session endpoints the SPA uses and keeps one cookie jar.
#
# For one image, one audio file and the TTF referenced from note-type CSS it
# compares HTTP status, byte length and the sha256 of the downloaded body with
# the local file and with the media row.

set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
# shellcheck source=common.sh
source "$here/common.sh"

jar="$WORKDIR/mediajar.txt"
rm -f "$jar"
curl -fsS -c "$jar" -o /dev/null "$ENGRAM_URL/api/v1/auth/session"
csrf=$(awk '$6 == "csrf_double" {print $7}' "$jar")
curl -fsS -b "$jar" -c "$jar" -o /dev/null -X POST "$ENGRAM_URL/api/v1/auth/login" \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $csrf" \
  -d "$(printf '{"username":"%s","password":"%s"}' "$ENGRAM_ADMIN_USER" "$ENGRAM_ADMIN_PASSWORD")"

sha_for() { psql_engram -Atc "select sha256 from media_names where name = '$1'"; }

check() {  # check <engram-name> <local-file>
  local name="$1" local_file="$2" sha bytes status size got want
  sha=$(sha_for "$name")
  [[ -n "$sha" ]] || { echo "FAIL $name: no media_names row"; return 1; }
  bytes=$(psql_engram -Atc "select bytes from media where sha256 = '$sha'")
  status=$(curl -sS -b "$jar" -o "$WORKDIR/fetched.bin" -w '%{http_code}' "$ENGRAM_URL/media/$sha")
  size=$(wc -c <"$WORKDIR/fetched.bin" | tr -d ' ')
  got=$(sha256sum -b "$WORKDIR/fetched.bin" 2>/dev/null | cut -d' ' -f1 || shasum -a 256 "$WORKDIR/fetched.bin" | cut -d' ' -f1)
  want=$(sha256sum -b "$local_file" 2>/dev/null | cut -d' ' -f1 || shasum -a 256 "$local_file" | cut -d' ' -f1)
  printf '%-46s sha=%s… http=%s bytes=%s media_row=%s match=%s\n' \
    "$name" "${sha:0:12}" "$status" "$size" "$bytes" "$([[ "$got" == "$want" && "$size" == "$bytes" ]] && echo YES || echo NO)"
  [[ "$status" == "200" && "$got" == "$want" && "$size" == "$bytes" ]]
}

# An image, an audio clip and the font that note-type CSS references (the one
# filename Engram lowercases: `_NotoSansArabic-Regular.ttf` → `_notosansarabic-regular.ttf`).
img=$(psql_engram -Atc "select name from media_names where name like '%.png' order by name limit 1")
aud=$(psql_engram -Atc "select name from media_names where name like '%.mp3' order by name limit 1")

font=$(psql_engram -Atc "select name from media_names where name = '_notosansarabic-regular.ttf' limit 1")

rc=0
check "$img" "$MEDIA_DIR/$img" || rc=1
check "$aud" "$MEDIA_DIR/$aud" || rc=1
if [[ -n "$font" ]]; then
  check "$font" "$MEDIA_DIR/_NotoSansArabic-Regular.ttf" || rc=1
fi
[[ $rc -eq 0 ]] && echo "media read path OK" || echo "media read path FAILED"
exit $rc
