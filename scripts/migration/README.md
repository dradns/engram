# Migration PoC scripts (Anki → Engram, M0–M2)

Reproducible local pipeline used by [`docs/MIGRATION_POC.md`](../../docs/MIGRATION_POC.md):
restore the read-only Anki dump into PostgreSQL, start Engram on PostgreSQL,
build an `.apkg` from the snapshot, import it with progress, and verify parity.

Nothing here touches production: `03_fetch_media.sh` is a read-only `rsync`,
and every other script works on the local PostgreSQL and the local container.

```bash
export PGHOST=127.0.0.1 PGPORT=55433 PGUSER=postgres PGPASSWORD=refactor
export DUMP=/tmp/engram-migration/lang_anki_migration.dump

./00_restore_snapshot.sh      # dump → anki_src_poc
./01_start_engram.sh          # Engram on PostgreSQL :8081
./03_fetch_media.sh           # optional: copy indexed media from the server
NO_MEDIA=1 ./02_build_apkg.sh # fast collection-only package
DRY_RUN=1 ./04_import.sh      # parse + count, write nothing
./02_build_apkg.sh            # full package (collection + media)
./04_import.sh                # real import
./05_verify.sh                # parity table + media sha256 comparison
./06_api_mcp_smoke.sh         # REST + MCP read and review submit
./07_media_smoke.sh           # media read path, byte-exact
```

Defaults (ports, credentials, paths) live in `common.sh` and are overridable by
environment variables. The credentials are local PoC values — never reuse them
outside a throwaway machine.

`ui_smoke.py` is optional and needs Playwright with Chromium; the PoC ran it
from the `lang-local` virtualenv.
