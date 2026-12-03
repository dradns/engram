# Anki → Engram: M0–M2 data PoC

Status: **executed 2026-12-03 on the local Mac** (branch `migration`, no
production contact, nothing pushed). Scope: the M0–M2 part of
[`lang-local/docs/ENGRAM_MIGRATION_PLAN.md`][plan] — start Engram on
PostgreSQL, build an `.apkg` from the production snapshot, import it, and report
parity plus every loss/approximation.

[plan]: ../../lang-local/docs/ENGRAM_MIGRATION_PLAN.md

## Кратко (для решения)

- Engram **v0.4.0** поднят локально на PostgreSQL 16 (порт 8081, не SQLite),
  полностью воспроизводимыми PoC-кредами.
- Из снимка прода собран **.apkg современного формата**: 3.47 ГБ,
  collection (schema 18 protobuf как есть) + 40 210 файлов медиа.
- Импорт через REST API: **200 OK за 318 с**, `notes 7253 / cards 7327 /
  reviews 354 / FSRS states 7327 / media 38 637 уникальных содержимых`.
- **Потерь notes/cards/decks/notetypes/тегов/media нет.** Медиа сверено
  побайтно по sha256: локальные файлы = таблица `media`, 3 482 879 951 Б,
  расхождений 0.
- Проверены REST, MCP (31 инструмент) и UI: чтение, показ ответа, отправка
  оценки руками в браузере, плюс MCP `submit_review`.
- Повторный импорт идемпотентен по notes/cards/media, **но создаёт дубликат
  notetype** (у двух типов Anki одинаковый `original_id`) — тикет до M8, §9.
- 15 задокументированных конверсий/приближений (ниже), из них реально важные:
  дерево колод → одна колода + `deck_path`; неиспользуемые notetypes
  отбрасываются; **нет answer specs → машинная проверка ответов (gate)
  недоступна**; 677 неиспользуемых медиафайлов помечаются orphaned и будут
  удалены через 7 дней; FSRS-состояние для карточек без revlog считается из
  SM-2 и не совпадает с Anki 1:1.
- Блокеров для M0–M2 нет. Для M3+ главные вопросы: дерево колод в UI,
  answer specs/gate (M5), политика «мусорных» медиа.

## 1. What was actually done

| step | result |
|---|---|
| M0.1 restore the read-only dump into local PostgreSQL | `anki_src_poc`, 16 tables, counts below |
| M0.2 start Engram on PostgreSQL (not SQLite) | `engram-poc` container, `:8081`, 22 migrations, 36 tables |
| M0.3 copy media (read-only rsync) | 40 210 files, 3 501 267 069 B, byte-exact |
| M1 build `.apkg` from the snapshot | 3 472 757 919 B, 40 210 media entries, 13.3 s |
| M2 import into a clean Engram | `200`, 317.7 s, full report below |
| M2 parity + media sha256 comparison | all rows accounted for; 0 unexplained gaps |
| M2 REST + MCP + browser UI checks | reads, review submit, MCP review submit, UI grade |
| M2 re-import into the same deck | notes idempotent by GUID, media reused — but one duplicate note type appeared (§9) |

Everything ran locally. The only server-side action is `rsync` **reading** the
media directory (script `03_fetch_media.sh`); no writes, no deploys, no pushes.

## 2. Environment

| item | value |
|---|---|
| Engram image | `nite07/engram:latest` = `sha256:b7e7124a9439128dc93678ca3a712abc9d650ac577abd3c74a4839de872a3faf` |
| Engram version | `v0.4.0` (`docker exec engram-poc engram version`) |
| database | PostgreSQL 16.16, `127.0.0.1:55433`, database `engram_poc`, user `postgres` |
| Docker | 24.0.2 (Docker Desktop, macOS arm64) |
| Engram port | `127.0.0.1:8081` (host 8080 is taken by an unrelated service) |
| media volume | host bind `/tmp/engram-migration/engram-media` → `/data/media` |
| work dir | `/tmp/engram-migration/poc` (reports, package, screenshots) |

Container environment (deterministic, PoC-only credentials — never reuse):

```text
DB_DRIVER=postgres
DB_DSN=postgres://postgres:refactor@host.docker.internal:55433/engram_poc?sslmode=disable
AUTO_MIGRATE=1
BASE_URL=http://127.0.0.1:8081
MEDIA_DIR=/data/media
SESSION_SECRET=ZW5ncmFtLXBvYy1zZXNzaW9uLXNlY3JldC0zMmIhISE=
ENCRYPTION_KEY=ZW5ncmFtLXBvYy1lbmNyeXB0aW9uLWtleS0zMmIhISE=
PACKAGE_MAX_BYTES=8589934592
PACKAGE_MAX_UNPACKED_BYTES=8589934592
```

The package caps are raised above the shipped defaults (2 GiB package /
4 GiB unpacked) only because this collection's media alone is 3.5 GB.

## 3. Source snapshot: facts and drift from the plan

The restored dump is `lang_anki` (schema `anki_compat`, Anki schema 18). It is
**fresher than the numbers in the plan**: the plan was written from the same
snapshot family, but the dump holds 17 more notes, 17 more cards and 7 more
revlog rows.

| source table | rows |
|---|---:|
| `notes` | 7 253 |
| `cards` | 7 327 |
| `decks` | 7 (one empty `Default`) |
| `notetypes` | 19 (9 referenced by notes) |
| `templates` | 23 (11 under the 9 used note types) |
| `fields` | 377 (293 under the used note types) |
| `revlog` | 354 |
| `graves` | 5 882 (2 940 note + 2 940 card tombstones) |
| `media_index` | 40 210 rows / 3 501 267 069 B |
| distinct tags | 18 |

Card mix: 7 249 new, 25 learning, 53 review, 6 suspended (`queue = -1`).
Collection creation time `col.crt = 1796000400`.

Media reality check (worth fixing in the plan):

* `media_index` and the server directory agree on every one of the 40 210
  indexed files — same names, same sizes.
* The server directory holds **1 584 additional GIF files (13 230 280 687 B)**
  that the collection does not index (handwriting stroke frames). They were not
  copied: they are not part of the collection, and a full copy would have been
  16.7 GB instead of 3.3 GB.
* So “media = 41 794 files” in the plan is “41 794 files on disk”, while the
  collection's media is 40 210 files / 3.26 GiB.

## 4. M0 — Engram on PostgreSQL

```console
$ scripts/migration/00_restore_snapshot.sh
restoring /tmp/engram-migration/lang_anki_migration.dump → anki_src_poc
 table_name  | count
-------------+-------
 cards       |  7327
 decks       |     7
 fields      |   377
 graves      |  5882
 media_index | 40210
 notes       |  7253
 notetypes   |    19
 revlog      |   354
 tags        |    18
 templates   |    23

$ scripts/migration/01_start_engram.sh
waiting for Engram on http://127.0.0.1:8081 — up
container: engram-poc Up 1 second 0.0.0.0:8081->8080/tcp
{"level":"INFO","msg":"schema synchronized","migrations_applied":22}
{"level":"INFO","msg":"http server listening","addr":"0.0.0.0:8080"}
 tables
--------
     36
```

Engram's own migrations created 36 tables; the database is 110 MB after the
import. The first admin (`pocadmin`) and an API key with
`read,write,review,keys` scopes are created by
`engram_auth.sh`; the key lands in `/tmp/engram-migration/poc/api-key.txt`
(mode 600).

## 5. M1 — building the `.apkg`

```console
$ scripts/migration/03_fetch_media.sh
fetching 40210 files from dradronics:/srv/anki/data/users/nikita/media/ → /tmp/engram-migration/media
Number of files transferred: 40210
Total file size: 3501267069 B
local media: 40210 files, 3.3G

$ scripts/migration/02_build_apkg.sh
exported staging CSVs to /tmp/engram-migration/poc/staging
{
  "collection_bytes": 42209280,
  "counts": {"cards": 7327, "config": 28, "deck_config": 1, "decks": 7,
             "fields": 377, "graves": 5882, "notes": 7253, "notetypes": 19,
             "revlog": 354, "tags": 18, "templates": 23},
  "media_bytes": 3501267069,
  "media_count": 40210,
  "media_entries": 40210,
  "media_missing_bytes": 0,
  "package_bytes": 3472757919,
  "seconds": 13.3,
  "zip_media_bytes": 3461555372
}
package: /tmp/engram-migration/poc/build/lang_anki_poc.apkg (3.2G)
```

### Why this layout

The snapshot already *is* Anki schema 18, so the package is written in Anki's
**modern** `.apkg` layout:

```text
meta                       protobuf, version = 3
collection.anki21b         zstd(SQLite schema 18: col, notes, cards, revlog,
                           graves, notetypes, templates, fields, decks,
                           deck_config, config, tags)
media                      zstd(MediaEntries protobuf: name, size, sha1)
0 … 40209                  zstd(frame) per media file
```

Note types, templates, decks and deck configs travel as the **original
protobuf blobs** (`config`, `common`, `kind` bytea columns), so nothing about
presentation is re-encoded on the way in — Engram decodes them exactly as it
decodes a package written by Anki. The builder (`build_apkg.py`) is ~370 lines
of stdlib Python (SQLite + `compression.zstd` + manual protobuf frames) and is
deterministic: fixed zip timestamps, sorted media order.

Media is restricted to the names the collection's `media_index` knows, which
also keeps the 1 584 unindexed server GIFs and any AppleDouble junk out.

## 6. M2 — importing

```console
$ scripts/migration/04_import.sh
importing 3.2G from /tmp/engram-migration/poc/build/lang_anki_poc.apkg (target=new_deck)
HTTP 200 in 317.721403s, uploaded 3472758588 bytes
  target                 new_deck
  dry_run                False
  deck_id                01a23a38-2611-7a10-bfc0-bcebd89076c7
  notes_created          7253
  notes_updated          0
  notes_skipped          0
  cards_created          7327
  cards_skipped          0
  media_new              38637
  media_missing          0
  progress_applied       7327
  progress_skipped       0
  states_skipped         0
  reviews_applied        354
  reviews_skipped        0
  reviews_discarded      0
  progress_discarded     False
  answer_specs_missing   9
  preset_mode            new
```

A first `DRY_RUN=1` pass on a media-less package validated the reader before
spending the upload: same 7 253/7 327/7 327/354 counters, `media_missing`
39 516 (all references, since no bytes were in that package), 35.9 s.

`match_rule = anki_guid`: Engram stores the Anki GUID as
`notes.external_ref = "anki:<guid>"`, which is also the in-place re-import key.

## 7. Parity

`scripts/migration/05_verify.sh` (source SQL vs Engram SQL, then media):

| what | Anki snapshot | Engram | verdict | note |
|---|---:|---:|---|---|
| notes | 7 253 | 7 253 | mapped | `external_ref` keeps the GUID |
| cards | 7 327 | 7 327 | mapped | one card per Anki card |
| decks | 7 | 1 | mapped | one deck + per-card `deck_path` (5 paths) |
| note types | 19 | 9 | mapped | only types referenced by notes are imported (measured after the first import, before the re-import of §9) |
| tags (distinct) | 18 | 18 | mapped | per-note tag arrays |
| revlog rows | 354 | 354 | mapped | one Engram review row per usable revlog row |
| scheduling states | 7 327 | 7 327 | mapped | Anki cards → FSRS `card_states` |
| media files | 40 210 names | 40 210 names | mapped | content-addressed: 38 637 distinct contents |
| media bytes | 3 501 267 069 | 3 482 879 951 | mapped | source total counts duplicate contents twice |

Scheduling states by kind, immediately after import (before the test reviews):

```text
Anki:   new=7249 learning=25 review=53 suspended=6
Engram: new=7249 learning=25 review=53 suspended=6
```

(The checks in §8 grade a few cards, so a later run of `05_verify.sh` may show
`reviews 357` and `learning=23 review=55` instead of these pristine numbers.)

Deck mapping is card-count exact:

| Anki deck | cards | Engram |
|---|---:|---|
| `chin_550` | 2 957 | top deck `chin_550` (`deck_path` NULL) |
| `fush_310` | 2 091 | `deck_path = fush_310` |
| `hindustani_200` | 1 363 | `deck_path = hindustani_200` |
| `RomanWords_ES` | 384 | `deck_path = RomanWords_ES` |
| `RomanWords_PT` | 384 | `deck_path = RomanWords_PT` |
| `Романские (…)` | 148 | `deck_path = Романские (…)` |
| `Default` | 0 | dropped (empty deck, by design) |

### Sample scheduling state

Anki review cards store `due` as days since collection creation; Engram stores
an absolute timestamp. Five review cards compared one-to-one by GUID:

```text
guid=ad1718e36ba658c2f2bf anki due=2 ivl=1 factor=2500 reps=2
  → engram due=2026-12-02 scheduled_days=1 state=review
    stability=7.3153 difficulty=2.1112  OK
guid=6642d25d881f91bbb723 …  OK
guid=719a9d1aa0be5a9e8715 …  OK
guid=68f12c105b1468813a7f …  OK
guid=6af2fff6444e2a39afc6 anki due=3 ivl=1 factor=2500 reps=2
  → engram due=2026-12-03 scheduled_days=1  OK
```

`due` and `scheduled_days` survive exactly. Stability/difficulty are derived
(see approximation 6) — these cards have no revlog, all five got the same
SM-2-derived stability, which is honest evidence of the approximation.

### Media, byte level

* Filenames: 40 210 / 40 210 present (one name is lowercased, see 10).
* Contents: Engram's `media` table is content-addressed, so equal bytes collapse.
  40 210 names → 38 637 distinct contents → 3 482 879 951 B (source total
  3 501 267 069 B includes 1 573 reused names).
* Full sha256 set comparison of the local files against `media`: **0 only
  local, 0 only Engram, 0 size mismatches**.
* 677 unreferenced contents (24 936 810 B) are marked `orphaned_at` by Engram's
  hourly media-reclamation worker (within an hour of the import; the worker had
  not run yet when the verification above was captured, so it shows
  `orphan_marked 0`). They stay for a 7-day grace period and are then deleted
  (see 11).
* `GET /media/<sha256>` returns the exact bytes (png/mp3/ttf checked, see 8).

## 8. REST, MCP and UI

`scripts/migration/06_api_mcp_smoke.sh` (transcript in
`/tmp/engram-migration/poc/smoke-report.txt`):

```text
REST GET /api/v1/decks                      200  → 1 deck: chin_550
REST GET /api/v1/review/due?deck=…&limit=1  200  → card in state learning, fields f0…f13
REST POST /api/v1/review {rating:3}         200  → state review, due 2026-12-12, stability 10.96
REST GET /api/v1/stats/summary              200  → notes 7253, cards 7327, due 59 (right after the import)
MCP  initialize                             200  → protocol 2025-06-18, server "engram" (version "dev" in the MCP handshake)
MCP  tools/list                             200  → 31 tools
MCP  tools/call list_decks                  200
MCP  tools/call get_due_cards               200
MCP  tools/call submit_review {rating:4}    200  → state review, due 2026-12-23, stability 18.52
MCP  tools/call get_stats                   200
MCP  tools/call search_notes                200
```

The MCP handshake used here is Streamable HTTP: `POST /mcp` with
`Accept: application/json, text/event-stream`, session id from the
`Mcp-Session-Id` response header, API key as `Bearer`.

Browser UI (`scripts/migration/ui_smoke.py`, Playwright + Chromium):

| page | result |
|---|---|
| `/` | deck list and today's counters render (`20 new / 56 review / 3 reviewed`) |
| `/decks/<id>` | 7 253 cards listed with `anki:` references and tags |
| `/review?deck=<id>` | card renders, “Show answer” reveals the four FSRS ratings |
| grading | clicking 良好 (Good) submitted a review and advanced the queue |

![Engram home after the import](images/migration-home.png)
![Deck content after the import](images/migration-deck.png)
![Review page with the four FSRS ratings](images/migration-review.png)

Media read path (`scripts/migration/07_media_smoke.sh`):

```text
chin200_mnemonic_024.png                       http=200 bytes=1862306 match=YES
_fush310_grammar_08188f3df7dfd2bd308f5342.mp3  http=200 bytes=11232   match=YES
_notosansarabic-regular.ttf                    http=200 bytes=194176  match=YES
media read path OK
```

Worth knowing: `/media/<sha256>` accepts a **browser session**, not an API key
(an API key gets `303 → /login`). The SPA uses the session; agents should use the
API's media endpoints or the card renderer.

## 9. Re-import (idempotency), and one real defect it exposed

The same package was posted a second time into the existing deck
(`target=into_deck:<deck_public_id>`, `on_conflict=update`):

```console
$ TARGET=into_deck:<deck_public_id> scripts/migration/04_import.sh
HTTP 200 in 228.593156s, uploaded 3472758626 bytes
  target                 into_deck
  notes_created          0
  notes_updated          7253
  cards_created          0
  cards_skipped          0
  media_new              0
  media_missing          0
  progress_applied       0
  progress_skipped       0
  states_skipped         7327
  reviews_applied        0
  reviews_skipped        354
```

Notes and cards stay unique (matched by `anki_guid`), the deck is not
duplicated, media bytes are not re-uploaded, and the imported progress is left
alone because the local states are newer than the package. That is the behaviour
M8's rehearsal needs.

**But the re-import created a duplicate note type.** After the first import the
deck had 9 note types; after the re-import it has 10, two of them named
`Roman Anki PT-BR Vocabulary v1 (one-way)` (ids 17 and 19, 0 and 384 notes, both
with identical configs), and 384 notes were re-pointed to the new row.

Root cause: the snapshot contains two note types (`… PT-BR Vocabulary v1` and
`… ES Vocabulary v1`) that are clones of the same source and carry the **same
`original_id` (1429625767)**. `resolvePackageNoteTypes` matches note types by
`anki_origin.notetype_id` only (`internal/store/apkg_import.go`), so on
re-import one origin id maps to two package types, the first one fails the
structural comparison against the other's config, and a new type is created
(ids 18/19 then share the origin again). Content is intact — every note kept its
fields, 0 notes lost cards, templates remapped by ordinal — but the note-type
library grows and note-type ids churn on every re-import.

Impact: harmless for a one-shot migration, **not** acceptable for M8's repeated
rehearsals or for the cutover re-import. Fix options: match note types by
(deck, name) before falling back to origin id, or make `original_id` unique per
deck on import. Expected upstream work, worth a ticket now.


## 10. Losses and approximations — the complete list

Nothing here is a surprise to the data model; each row is a decision or a
mapping the report should carry into M3+.

| # | Anki | Engram | kind | impact / action |
|---|---|---|---|---|
| 1 | 7 decks in a tree | **1 deck + `cards.deck_path`** (5 paths) | mapped | card counts preserved exactly; subdeck names are a per-card label, not a browsable deck. M3/UI decision needed. |
| 2 | 19 notetypes / 23 templates / 377 fields | 9 / 11 / 293 | dropped | only types referenced by notes are imported; the unused definitions (5 stock + 5 custom variants) are lost. Recoverable from the snapshot; decide if the library must keep them. |
| 3 | 5 882 `graves` tombstones | not imported | dropped | no data effect: the snapshot already excludes the deleted notes/cards; graves exist for sync only. |
| 4 | `config` (28 keys), `col.conf` (`nextPos` etc.) | not imported | dropped | new-card order and some UI/collection preferences are not carried; Anki's daily new limit is replaced by the preset. |
| 5 | deck config → preset | 1 preset: retention 0.9, steps 1m/10m, max 36 500 d, **default FSRS weights** | mapped | package weights are not applied (`apply_weights` off by default); Engram starts from default weights and can optimise later. |
| 6 | `due`/`ivl`/`factor`/`type` | FSRS state (`due_at`, `scheduled_days`, `stability`, `difficulty`); when a card has no usable revlog history, memory is derived from SM-2 | approximation | due dates and day counts match; **stability/difficulty are not Anki's memory state** (the code says so explicitly), so the first FSRS intervals after cutover will differ from Anki's schedule. |
| 7 | revlog rows | `reviews` rows: rating from `ease`, `state_before` **derived** from the row type | approximation | Anki's log carries no pre-rating state; 169 rows land as `state_before = new`, 185 as `learning`. Undo/history semantics are approximate. |
| 8 | revlog `time`, `factor`, `lastIvl` | `elapsed_ms` where usable; ease factor has no FSRS field | approximation | review-time statistics partially preserved; the SM-2 ease factor itself is not stored. |
| 9 | new cards with `due` = position (0…2 942) | `state = new`, `due_at = NULL` | mapped | new cards are ordered by Engram's own new-card queue, not by Anki's positions. |
| 10 | media filename case | **lowercased** (`_NotoSansArabic-Regular.ttf` → `_notosansarabic-regular.ttf`) | mapped | Engram's clash rule folds names; references are rewritten in note fields **and** note-type CSS, so rendering is unaffected. One name differs in `media_names`. |
| 11 | unused media files stay forever | 677 unreferenced contents marked orphaned; deleted after 7 days | product decision | `media_index` rows that no note references (24.9 MB). Anki keeps them; Engram reclaims them. If they must survive, restore them as referenced assets or pin them. |
| 12 | note types with no engram answer-spec key | `answer_specs_missing = 9` | loss | **machine grading is unavailable for every imported note type** — reviews are self-graded (`1…4`). This is the blocker for the gate/handwriting feature (plan M5) and must be designed, not inherited. |
| 13 | Anki `type`/`queue` semantics (learning steps in seconds, filtered decks) | `type`→state, `queue -1`→`suspended_at`, learning `due` read as Unix seconds, day values as days since `crt` | mapped with rules | learning cards' due timestamps land in the past for already-due items, which is correct; filtered-deck state (`odid/odue`) is not represented as a filtered deck. |
| 14 | note GUID | `notes.external_ref = "anki:<guid>"` | mapped | keeps provenance and the in-place re-import key; any consumer that matches on GUID must use this prefixed form. |
| 15 | media served by filename | content-addressed `/media/<sha256>` + `media_names` per deck | mapped | URLs change; the BFF/media layer must resolve names → sha (M3). Media serving requires a session, not an API key. |

Not a loss, but a stats artefact: `/stats/summary.reviews_total` counts only
reviews whose `state_before` is learning/review (185 of the 354 imported rows);
the `reviews` table keeps all 354 (the fresh instance reports
`reviews_total: 185`). Worth knowing when comparing "reviews for the last year"
in the old and new dashboards.

## 11. Blockers, risks, next steps

No blocker for M0–M2: the whole path runs, and every count has a category.

Risks to carry into M3+:

1. **Answer specs / gate (M5)** — the import leaves all 9 note types without
   answer specs. Handwriting/gate grading has to be rebuilt as a site layer or
   as Engram answer specs; nothing is inherited.
2. **Deck tree (M3/UI)** — `deck_path` is data, not navigation. The UI shows one
   deck; users coming from Anki expect to browse `fush_310`, `hindustani_200`,
   etc.
3. **Media reclamation policy** — 677 unreferenced files will disappear after
   7 days. Decide before cutover whether that is acceptable (Anki kept them).
4. **FSRS conversion** — the first intervals after cutover will differ for cards
   without usable review history; see approximations 6–8.
5. **Multi-user** — the import files everything under one account; per-user
   progress and shared decks (M6) are untouched by this PoC.
6. **Re-import is not fully idempotent** — notes/cards/media are, but a duplicated
   `original_id` in two Anki note types makes Engram create a new note type on
   every re-import and move 384 notes onto it (§9). Fix before M8 rehearsals.
7. **Media scale** — 3.5 GB / 40 210 files imported fine locally; the production
   import path should be measured with the real disk and reverse proxy (M8).

## 12. Reproduce

```bash
cd <hardfork>            # branch `migration`
export PGHOST=127.0.0.1 PGPORT=55433 PGUSER=postgres PGPASSWORD=refactor
export DUMP=/tmp/engram-migration/lang_anki_migration.dump
export WORKDIR=/tmp/engram-migration/poc
export MEDIA_DIR=/tmp/engram-migration/media            # or run 03_fetch_media.sh
export ENGRAM_MEDIA_DIR=/tmp/engram-migration/engram-media

scripts/migration/00_restore_snapshot.sh                # dump → anki_src_poc
scripts/migration/01_start_engram.sh                    # Engram on PostgreSQL :8081
scripts/migration/03_fetch_media.sh                     # optional, needs the server
NO_MEDIA=1 scripts/migration/02_build_apkg.sh           # fast collection-only package
DRY_RUN=1 scripts/migration/04_import.sh                # parse + count, write nothing
scripts/migration/02_build_apkg.sh                      # full package (3.5 GB)
scripts/migration/04_import.sh                          # real import
scripts/migration/05_verify.sh                          # parity + media sha256
scripts/migration/06_api_mcp_smoke.sh                   # REST + MCP reads and reviews
scripts/migration/07_media_smoke.sh                     # media read path
/Users/dradns/.../lang-local/.venv/bin/python scripts/migration/ui_smoke.py  # browser check:
#   export ENGRAM_URL=http://127.0.0.1:8081 ENGRAM_ADMIN_USER=pocadmin
#   export ENGRAM_ADMIN_PASSWORD='PocAdminPass!2026' DECK_PUBLIC_ID=<deck public id>
#   (deck public id: GET /api/v1/decks with the API key, field `id`)
```

Every script reads its defaults from `scripts/migration/common.sh`; override any
of them by exporting the variable first. Artifacts (package, reports,
screenshots) stay in `$WORKDIR`, outside the repository.

Scripts:

| file | purpose |
|---|---|
| `00_restore_snapshot.sh` | `pg_restore` the read-only dump, print source counts |
| `01_start_engram.sh` | create the database, start Engram on PostgreSQL with the PoC env |
| `02_build_apkg.sh` | export the schema-18 tables to CSV and build the `.apkg` |
| `build_apkg.py` | the builder: SQLite collection + protobuf frames + zstd media |
| `03_fetch_media.sh` | read-only rsync of indexed media from the server |
| `04_import.sh` | REST import with `include_progress`; dry-run support |
| `05_verify.sh` | parity table + media name/sha256 comparison |
| `verify_report.py` | the comparison and the loss taxonomy behind it |
| `media_verify.py` | local files vs Engram `media` table by sha256 |
| `06_api_mcp_smoke.sh` / `smoke.py` | REST and MCP read + review submit |
| `07_media_smoke.sh` | media read path, byte-exact |
| `ui_smoke.py` | Playwright check of the review UI (optional dependency) |
| `engram_auth.sh` | first-admin bootstrap + API key helper |
| `common.sh` | shared defaults for all of the above |
| `sql/source_counts.sql`, `sql/engram_counts.sql` | the two sides of the parity query |
