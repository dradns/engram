#!/usr/bin/env bash
# Shared defaults for the Anki → Engram M0–M2 PoC scripts.
#
# Every value can be overridden by exporting it before the script runs. The
# defaults are the ones the PoC on this Mac used: a local PostgreSQL restored
# from the read-only production dump, and a throwaway Engram container. None of
# these scripts talk to production; the only server-side action is a read-only
# rsync of media bytes (03_fetch_media.sh).
#
# These credentials are local PoC values. Never reuse them anywhere real.

set -euo pipefail

: "${PGHOST:=127.0.0.1}"
: "${PGPORT:=55433}"
: "${PGUSER:=postgres}"
: "${PGPASSWORD:=refactor}"

: "${SRC_DB:=anki_src_poc}"            # restored Anki schema-18 snapshot
: "${ENGRAM_DB:=engram_poc}"           # Engram's own database

: "${ENGRAM_CONTAINER:=engram-poc}"
: "${ENGRAM_IMAGE:=nite07/engram:latest}"
: "${ENGRAM_PORT:=8081}"
: "${ENGRAM_URL:=http://127.0.0.1:${ENGRAM_PORT}}"
: "${ENGRAM_MEDIA_DIR:=/tmp/engram-migration/engram-media}"

# Deterministic PoC keys (base64 of a 32-byte ASCII phrase). Replace for real use.
: "${SESSION_SECRET:=ZW5ncmFtLXBvYy1zZXNzaW9uLXNlY3JldC0zMmIhISE=}"
: "${ENCRYPTION_KEY:=ZW5ncmFtLXBvYy1lbmNyeXB0aW9uLWtleS0zMmIhISE=}"

: "${ENGRAM_ADMIN_USER:=pocadmin}"
: "${ENGRAM_ADMIN_EMAIL:=poc@example.com}"
: "${ENGRAM_ADMIN_PASSWORD:=PocAdminPass!2026}"

: "${DUMP:=/tmp/engram-migration/lang_anki_migration.dump}"
: "${MEDIA_MANIFEST:=/tmp/engram-migration/anki_media_manifest.tsv}"
: "${MEDIA_DIR:=/tmp/engram-migration/media}"
: "${MEDIA_SRC:=dradronics:/srv/anki/data/users/nikita/media/}"
: "${WORKDIR:=/tmp/engram-migration/poc}"
: "${API_KEY_FILE:=${WORKDIR}/api-key.txt}"

export PGHOST PGPORT PGUSER PGPASSWORD SRC_DB ENGRAM_DB
export ENGRAM_URL ENGRAM_CONTAINER ENGRAM_IMAGE ENGRAM_PORT ENGRAM_MEDIA_DIR
export SESSION_SECRET ENCRYPTION_KEY
export ENGRAM_ADMIN_USER ENGRAM_ADMIN_EMAIL ENGRAM_ADMIN_PASSWORD
export DUMP MEDIA_MANIFEST MEDIA_DIR MEDIA_SRC WORKDIR API_KEY_FILE

mkdir -p "$WORKDIR"

psql_src() { psql -X -v ON_ERROR_STOP=1 -d "$SRC_DB" "$@"; }
psql_engram() { psql -X -v ON_ERROR_STOP=1 -d "$ENGRAM_DB" "$@"; }
