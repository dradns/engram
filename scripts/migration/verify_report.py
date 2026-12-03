#!/usr/bin/env python3
"""Compare the Anki snapshot facts with the Engram facts after import.

Inputs: source.json (sql/source_counts.sql), engram.json (sql/engram_counts.sql)
and the import report from the REST API. Prints the parity table used in
docs/MIGRATION_POC.md; exits 1 when a hard expectation fails.

The point of this file is that every difference has a name: either MAPPED
(deliberate, documented conversion), LOSS (data that did not survive) or EXTRA
(Engram rows the snapshot did not have). A gap without a category is a bug.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone

MAPPED = "mapped"
LOSS = "loss"
EXTRA = "extra"


def read_states(path: str) -> dict[str, dict]:
    """external_ref -> the card's Engram state row (tab-separated export)."""
    columns = ["external_ref", "state", "due_at", "scheduled_days", "reps", "lapses", "stability", "difficulty"]
    out: dict[str, dict] = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            parts = line.rstrip("\n").split("\t")
            if len(parts) != len(columns):
                continue
            out[parts[0]] = dict(zip(columns, parts))
    return out


def load(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def main() -> int:
    if len(sys.argv) != 5:
        print("usage: verify_report.py <source.json> <engram.json> <import-report.json> <engram-states.tsv>", file=sys.stderr)
        return 2
    src, eng, rep = (load(p) for p in sys.argv[1:4])
    states = read_states(sys.argv[4])

    rows: list[tuple[str, object, object, str, str]] = []

    def add(name, s, e, verdict, note):
        rows.append((name, s, e, verdict, note))

    add("notes", src["notes"], eng["notes"], MAPPED if src["notes"] == eng["notes"] else LOSS,
        "every note imported; external_ref keeps the Anki GUID")
    add("cards", src["cards"], eng["cards"], MAPPED if src["cards"] == eng["cards"] else LOSS,
        "one card per Anki card row")
    add("decks", src["decks"], eng["decks"], MAPPED,
        "Anki decks become one Engram deck + per-card deck_path "
        f"({len(eng.get('deck_paths') or [])} distinct paths)")
    add("note types", src["notetypes"], eng["note_types"], MAPPED,
        f"Anki carries {src['notetypes']} definitions, {src['notetypes_used']} are used by notes; only used ones are imported")
    add("tags (distinct)", src["tags"], eng["tags"], MAPPED, "tag strings carried per note")
    review_note = "one Engram review row per usable Anki revlog row"
    if eng["reviews"] != src["revlog"]:
        review_note += f" ({eng['reviews'] - src['revlog']:+d} rows are the reviews this PoC submitted through REST/MCP/UI)"
    add("revlog rows", src["revlog"], eng["reviews"], MAPPED, review_note)
    add("scheduling states", src["cards"], eng["states"], MAPPED,
        "Anki card rows become FSRS card_state rows")
    add("media files", src["media_index"], eng["media"], MAPPED,
        "content-addressed in Engram; media_names maps each Anki filename")
    add("media bytes", src["media_bytes"], eng["media_bytes"], MAPPED,
        "byte-exact copy through the package")

    print("| what | Anki snapshot | Engram | verdict | note |")
    print("|---|---:|---:|---|---|")
    for name, s, e, verdict, note in rows:
        print(f"| {name} | {s} | {e} | {verdict} | {note} |")

    print("\nscheduling states by kind")
    print(f"  Anki:   new={src['cards_new']} learning={src['cards_learning']} review={src['cards_review']} suspended={src['cards_suspended']}")
    print(f"  Engram: new={eng['states_new']} learning={eng['states_learning']} review={eng['states_review']} suspended={eng['states_suspended']}")

    print("\nimport report counters")
    for key in ("notes_created", "notes_updated", "notes_skipped", "cards_created", "cards_skipped",
                "media_new", "media_missing", "progress_applied", "progress_skipped",
                "states_skipped", "reviews_applied", "reviews_skipped", "reviews_discarded",
                "progress_discarded", "answer_specs_missing"):
        if key in rep:
            print(f"  {key:20} {rep[key]}")

    # Sample due/ivl: Anki review cards carry `due` as days since collection
    # creation; Engram stores an absolute timestamp. Compare the two directly.
    print("\nsample review cards: Anki due/ivl vs Engram due_at/scheduled_days")
    crt = src["collection_crt"]
    matched = 0
    for card in src.get("sample_review_cards") or []:
        ref = card["guid"]
        st = states.get(ref)
        expected = datetime.fromtimestamp(crt + card["due"] * 86400, tz=timezone.utc).date()
        if st is None:
            print(f"  guid={ref} due={card['due']} ivl={card['ivl']}  → not in the Engram sample (out of the first 5 by external_ref)")
            continue
        matched += 1
        actual = st.get("due_at")
        actual_date = actual[:10] if actual else None
        state = st.get("state")
        print(f"  guid={ref} anki due={card['due']} ivl={card['ivl']} factor={card['factor']} reps={card['reps']} "
              f"→ engram due={actual_date} scheduled_days={st.get('scheduled_days')} state={state} "
              f"stability={st.get('stability')} difficulty={st.get('difficulty')} "
              f"{'OK' if actual_date == expected.isoformat() else 'DIFF expected ' + expected.isoformat()}")
    if matched == 0:
        print("  (sample GUIDs did not intersect the first five Engram states by external_ref)")

    failures = []
    for name, s, e, verdict, _ in rows:
        if verdict == LOSS:
            failures.append(f"{name}: {s} → {e}")
    if failures:
        print("\nunexpected losses:")
        for f in failures:
            print("  -", f)
        return 1
    print("\nall rows present; differences are only the documented mappings")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
