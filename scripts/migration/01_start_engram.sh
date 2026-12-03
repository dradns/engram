#!/usr/bin/env bash
# M0.2 — start Engram locally on PostgreSQL (never SQLite for this PoC), with
# deterministic throwaway credentials on a non-default port.
#
#   ./01_start_engram.sh              # published image (upstream v0.4.0)
#   NATIVE=1 ./01_start_engram.sh     # binary built from this branch (M2.3 fixes)
#
# The database is created if missing; Engram runs its own migrations at startup
# (AUTO_MIGRATE=1). The media directory is a host bind mount so the PoC can
# inspect what the import actually wrote.
#
# NATIVE=1 runs $ENGRAM_BIN (see 00_build_engram.sh) as a background process
# instead of a container, so the replay exercises the note type identity fix in
# this branch. The pid and log land in $WORKDIR; stop it with
# `kill "$(cat "$WORKDIR/engram-native.pid")"`.
#
# Package caps are raised above the 2 GiB / 4 GiB defaults because the full
# media set is ~3.3 GiB; the defaults are documented in
# internal/store/package_import.go.

set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
# shellcheck source=common.sh
source "$here/common.sh"

psql -X -d postgres -Atc "select 1 from pg_database where datname = '$ENGRAM_DB'" | grep -q 1 \
  || psql -X -d postgres -c "CREATE DATABASE \"$ENGRAM_DB\"" >/dev/null

mkdir -p "$ENGRAM_MEDIA_DIR"

if [[ "${NATIVE:-0}" == "1" ]]; then
  bin="${ENGRAM_BIN:-$WORKDIR/build/engram}"
  [[ -x "$bin" ]] || { echo "binary not found: $bin (run 00_build_engram.sh)" >&2; exit 1; }
  if [[ -f "$WORKDIR/engram-native.pid" ]] && kill -0 "$(cat "$WORKDIR/engram-native.pid")" 2>/dev/null; then
    echo "native Engram already running: pid $(cat "$WORKDIR/engram-native.pid")"
    exit 0
  fi
  echo "starting native Engram ($("$bin" version)) on $ENGRAM_URL"
  (
    cd "$WORKDIR"
    env SESSION_SECRET="$SESSION_SECRET" \
        ENCRYPTION_KEY="$ENCRYPTION_KEY" \
        DB_DRIVER=postgres \
        DB_DSN="postgres://${PGUSER}:${PGPASSWORD}@${PGHOST}:${PGPORT}/${ENGRAM_DB}?sslmode=disable" \
        AUTO_MIGRATE=1 \
        HTTP_ADDR="0.0.0.0:${ENGRAM_PORT}" \
        BASE_URL="$ENGRAM_URL" \
        MEDIA_DIR="$ENGRAM_MEDIA_DIR" \
        PACKAGE_MAX_BYTES=8589934592 \
        PACKAGE_MAX_UNPACKED_BYTES=8589934592 \
        "$bin" serve >>"$WORKDIR/engram-native.log" 2>&1 &
    echo $! >"$WORKDIR/engram-native.pid"
  )
  echo -n "waiting for Engram on $ENGRAM_URL"
  up=0
  for _ in $(seq 1 60); do
    if curl -fsS -o /dev/null "$ENGRAM_URL/"; then echo " — up"; up=1; break; fi
    echo -n "."; sleep 1
  done
  if [[ "$up" != "1" ]]; then
    echo
    echo "Engram did not become reachable; last log lines:" >&2
    tail -20 "$WORKDIR/engram-native.log" >&2 || true
    exit 1
  fi
  echo "native pid: $(cat "$WORKDIR/engram-native.pid")"
  grep -E "schema synchronized|listening" "$WORKDIR/engram-native.log" | tail -3
  psql_engram -c "select count(*) as tables from information_schema.tables where table_schema = 'public';"
  exit 0
fi

docker rm -f "$ENGRAM_CONTAINER" >/dev/null 2>&1 || true

# A container cannot reach the host's PostgreSQL on 127.0.0.1: inside the
# container that address is the container itself. Docker Desktop publishes the
# host as host.docker.internal; on a Linux host set ENGRAM_DB_HOST=172.17.0.1.
db_host="${ENGRAM_DB_HOST:-$PGHOST}"
case "$db_host" in
  127.0.0.1|localhost) db_host="host.docker.internal" ;;
esac
dsn="postgres://${PGUSER}:${PGPASSWORD}@${db_host}:${PGPORT}/${ENGRAM_DB}?sslmode=disable"

docker run -d --name "$ENGRAM_CONTAINER" \
  -p "${ENGRAM_PORT}:8080" \
  -e SESSION_SECRET="$SESSION_SECRET" \
  -e ENCRYPTION_KEY="$ENCRYPTION_KEY" \
  -e DB_DRIVER=postgres \
  -e DB_DSN="$dsn" \
  -e AUTO_MIGRATE=1 \
  -e BASE_URL="$ENGRAM_URL" \
  -e MEDIA_DIR=/data/media \
  -e PACKAGE_MAX_BYTES=8589934592 \
  -e PACKAGE_MAX_UNPACKED_BYTES=8589934592 \
  -v "${ENGRAM_MEDIA_DIR}:/data/media" \
  "$ENGRAM_IMAGE" >/dev/null

echo -n "waiting for Engram on $ENGRAM_URL"
up=0
for _ in $(seq 1 60); do
  if curl -fsS -o /dev/null "$ENGRAM_URL/"; then echo " — up"; up=1; break; fi
  echo -n "."; sleep 1
done
if [[ "$up" != "1" ]]; then
  echo
  echo "Engram did not become reachable; last log lines:" >&2
  docker logs --tail 20 "$ENGRAM_CONTAINER" >&2 || true
  exit 1
fi

docker ps --filter "name=$ENGRAM_CONTAINER" --format 'container: {{.Names}} {{.Status}} {{.Ports}}'
docker logs "$ENGRAM_CONTAINER" 2>&1 | grep -E "schema synchronized|listening" | tail -3
psql_engram -c "select count(*) as tables from information_schema.tables where table_schema = 'public';"
