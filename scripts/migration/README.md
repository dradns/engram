# Migration PoC scripts (Anki → Engram, M0–M2)

Reproducible local pipeline used by [`docs/MIGRATION_POC.md`](../../docs/MIGRATION_POC.md):
restore the read-only Anki dump into PostgreSQL, start Engram on PostgreSQL,
build an `.apkg` from the snapshot, import it with progress, and verify parity.
M2.3 adds the note type identity fix and its replay, M2.4 the deterministic
reconciliation report, M2.5 the media policy report, M2.6 the one-command replay.

Nothing here touches production: `03_fetch_media.sh` is a read-only `rsync`,
and every other script works on the local PostgreSQL and a local Engram.

```bash
export PGHOST=127.0.0.1 PGPORT=55433 PGUSER=postgres PGPASSWORD=refactor
export DUMP=/tmp/engram-migration/lang_anki_migration.dump

./00_restore_snapshot.sh      # dump → anki_src_poc
./01_start_engram.sh          # Engram on PostgreSQL :8081 (published image)
./03_fetch_media.sh           # optional: copy indexed media from the server
NO_MEDIA=1 ./02_build_apkg.sh # fast collection-only package
DRY_RUN=1 ./04_import.sh      # parse + count, write nothing
./02_build_apkg.sh            # full package (collection + media)
./04_import.sh                # real import
./05_verify.sh                # parity table + media sha256 comparison
./06_api_mcp_smoke.sh         # REST + MCP read and review submit
./07_media_smoke.sh           # media read path, byte-exact
```

The hardening replay runs a binary built from this branch (the published image
predates the note type fix):

```bash
export ENGRAM_DB=engram_hardened ENGRAM_PORT=8082 ENGRAM_URL=http://127.0.0.1:8082
export WORKDIR=/tmp/engram-migration/poc-hardened
export ENGRAM_MEDIA_DIR=/tmp/engram-migration/engram-media-hardened
export MEDIA_MANIFEST=/tmp/engram-migration/anki_media_manifest.tsv

./00_build_engram.sh                 # Go binary from this branch (+ SPA)
NATIVE=1 ./01_start_engram.sh        # native process, fresh database
./04_import.sh                       # first import
cp "$WORKDIR/import-report.json" "$WORKDIR/import-report-1.json"
TARGET=into_deck:<deck public id> ./04_import.sh   # re-import (§9.4)
cp "$WORKDIR/import-report.json" "$WORKDIR/import-report-reimport.json"
./05_verify.sh
./08_reconcile.sh                    # deterministic reconciliation (§14)
./09_media_policy.sh                 # media policy, read-only (§15)
```

`10_replay_idempotency.sh` performs the whole import → re-import → assertions →
reconciliation sequence on an empty database in one command and exits non-zero
on any created row, any changed note type identity, or any reconciliation gap.

Defaults (ports, credentials, paths) live in `common.sh` and are overridable by
environment variables. The credentials are local PoC values — never reuse them
outside a throwaway machine.

`ui_smoke.py` is optional and needs Playwright with Chromium; the PoC ran it
from the `lang-local` virtualenv.

Reports produced by the hardening scripts (all under `$WORKDIR`, outside the
repository):

| path | content |
|---|---|
| `reconcile/reconciliation.json` | the deterministic reconciliation (counts, duplicates, row sets, deck mapping) |
| `reconcile/reconciliation.md` | the same as a human-readable table |
| `reconcile/deck-map.json` | Anki deck → Engram deck + `deck_path`, per-path counts, navigation loss |
| `media/media-policy.json` / `.md` | media names, contents, orphans, files outside the collection, policy |
| `replay/` | import/re-import reports and note type snapshots of `10_replay_idempotency.sh` |
