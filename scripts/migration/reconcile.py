#!/usr/bin/env python3
"""Deterministic reconciliation report for the Anki -> Engram M0-M2 import.

The report answers three questions with one artifact:

* where does every source row go (notes, cards, reviews, states, media names),
* which rows exist more than once or not at all (hidden duplicates), and
* does a second import change anything (idempotency evidence from the import reports).

It carries no timestamps, sorts every list and serialises with sorted keys, so two runs over
the same databases and reports produce byte-identical output. Every non-equal count needs a
documented mapping from MIGRATION_POC.md (unused note types, flattened decks, content-addressed
media); anything else becomes an "unexplained" entry and the script exits 1.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def read_rows(path: str) -> list[list[str]]:
    rows: list[list[str]] = []
    with open(path, "r", encoding="utf-8", newline="") as fh:
        for line in fh:
            line = line.rstrip("\n")
            if not line:
                continue
            rows.append(line.split("\t"))
    return rows


def read_json(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def load_import_reports(specs: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for spec in specs:
        label, _, path = spec.partition("=")
        if not path:
            raise SystemExit(f"--import-report needs label=path, got {spec!r}")
        out[label] = read_json(path)
    return out


class Report:
    """Accumulates counts, sections and the list of unexplained gaps."""

    def __init__(self) -> None:
        self.counts: list[dict] = []
        self.sections: dict[str, object] = {}
        self.problems: list[str] = []

    def count(self, what: str, source, engram, verdict: str, note: str = "") -> None:
        self.counts.append({"what": what, "source": source, "engram": engram, "verdict": verdict, "note": note})
        if verdict == "unexplained":
            self.problems.append(f"count {what}: source={source} engram={engram}")

    def check(self, condition: bool, message: str) -> bool:
        if not condition:
            self.problems.append(message)
        return condition


def capped(values: list, limit: int = 50) -> dict:
    """A deterministic list for a report: sorted, with an explicit truncation marker."""
    ordered = sorted(values, key=lambda v: json.dumps(v, sort_keys=True, ensure_ascii=False))
    return {"count": len(ordered), "items": ordered[:limit], "truncated": max(0, len(ordered) - limit)}


def reconcile_cards(src_cards: list[list[str]], eng_cards: list[list[str]]) -> dict:
    src = {}
    src_dupes = []
    for guid, ordinal, deck in src_cards:
        key = (guid, int(ordinal))
        if key in src:
            src_dupes.append(key)
        src[key] = deck
    eng = {}
    eng_dupes = []
    for guid, ordinal, path, deck in eng_cards:
        key = (guid, int(ordinal))
        if key in eng:
            eng_dupes.append(key)
        eng[key] = (path, deck)

    only_source = sorted(f"{g}|{o}" for g, o in src.keys() - eng.keys())
    only_engram = sorted(f"{g}|{o}" for g, o in eng.keys() - src.keys())
    decks: dict[str, set] = {}
    for key, deck in src.items():
        if key in eng:
            path, eng_deck = eng[key]
            decks.setdefault(deck, set()).add((eng_deck, path))
    inverse: dict[str, set] = {}
    for key, (path, eng_deck) in eng.items():
        if key in src:
            inverse.setdefault(f"{eng_deck}|{path}", set()).add(src[key])

    mapping = []
    for deck in sorted(decks):
        targets = sorted(decks[deck])
        mapping.append({
            "anki_deck": deck,
            "cards": sum(1 for d in src.values() if d == deck),
            "engram": [{"deck": t[0], "deck_path": t[1] or None} for t in targets],
            "one_to_one": len(targets) == 1,
        })
    collisions = sorted(k for k, owners in inverse.items() if len(owners) > 1)
    return {
        "source_cards": len(src),
        "engram_cards": len(eng),
        "source_duplicate_keys": capped([f"{g}|{o}" for g, o in src_dupes]),
        "engram_duplicate_keys": capped([f"{g}|{o}" for g, o in eng_dupes]),
        "only_in_source": capped(only_source),
        "only_in_engram": capped(only_engram),
        "deck_mapping": mapping,
        "deck_mapping_not_a_function": capped([m["anki_deck"] for m in mapping if not m["one_to_one"]]),
        "engram_targets_shared_by_several_anki_decks": capped(collisions),
    }


def reconcile_reviews(src_rows: list[list[str]], eng_rows: list[list[str]]) -> dict:
    src = {}
    src_dupes = []
    for guid, ordinal, ms, ease, ivl, rtype in src_rows:
        key = (guid, int(ordinal), int(ms))
        if key in src:
            src_dupes.append(key)
        src[key] = {"ease": int(ease), "interval": int(ivl), "type": int(rtype)}
    eng = {}
    eng_dupes = []
    for guid, ordinal, ms, rating, before in eng_rows:
        key = (guid, int(ordinal), int(ms))
        if key in eng:
            eng_dupes.append(key)
        eng[key] = {"rating": int(rating), "state_before": int(before)}

    missing = sorted(f"{g}|{o}|{m}" for g, o, m in src.keys() - eng.keys())
    extra = sorted(
        ({"guid": g, "ordinal": o, "reviewed_at_ms": m, "rating": eng[(g, o, m)]["rating"],
          "state_before": eng[(g, o, m)]["state_before"]} for g, o, m in eng.keys() - src.keys()),
        key=lambda v: (v["guid"], v["ordinal"], v["reviewed_at_ms"]),
    )

    # The importer derives state_before from the row type because Anki's log has no pre-rating
    # state: 0 -> new (or learning when the card already had a row), 1 and 3 -> review, 2 -> relearning.
    derived_mismatches = []
    per_card: dict[tuple[str, int], list[tuple[int, int]]] = {}
    for (guid, ordinal, ms), row in src.items():
        per_card.setdefault((guid, ordinal), []).append((ms, row["type"]))
    expected: dict[tuple[str, int, int], int] = {}
    for (guid, ordinal), rows in per_card.items():
        seen = False
        for ms, rtype in sorted(rows):
            if rtype == 0:
                expected[(guid, ordinal, ms)] = 1 if seen else 0
            elif rtype in (1, 3):
                expected[(guid, ordinal, ms)] = 2
            elif rtype == 2:
                expected[(guid, ordinal, ms)] = 3
            seen = True
    rating_mismatches = []
    for key, want in expected.items():
        got = eng.get(key)
        if got is None:
            continue
        if got["state_before"] != want:
            derived_mismatches.append({"guid": key[0], "ordinal": key[1], "reviewed_at_ms": key[2],
                                       "want": want, "got": got["state_before"]})
        if got["rating"] != src[key]["ease"]:
            rating_mismatches.append({"guid": key[0], "ordinal": key[1], "reviewed_at_ms": key[2],
                                      "want": src[key]["ease"], "got": got["rating"]})
    extra_keys = sorted({(g, o) for g, o, _m in eng.keys() - src.keys()})
    return {
        "source_revlog": len(src),
        "engram_reviews_of_imported_cards": len(eng),
        "matched": len(src.keys() & eng.keys()),
        "local_review_cards": [{"guid": g, "ordinal": o} for g, o in extra_keys],
        "missing_in_engram": capped(missing),
        "in_engram_not_in_source": capped(extra),
        "source_duplicate_keys": capped([f"{g}|{o}|{m}" for g, o, m in src_dupes]),
        "engram_duplicate_keys": capped([f"{g}|{o}|{m}" for g, o, m in eng_dupes]),
        "rating_mismatches": capped(rating_mismatches),
        "derived_state_before_mismatches": capped(derived_mismatches),
    }


def reconcile_states(src_rows: list[list[str]], eng_rows: list[list[str]], crt: int,
                     local_review_keys: set[tuple[str, int]]) -> dict:
    """Compare scheduling state one card at a time.

    Columns: source (guid, ordinal, type, queue, due, ivl, reps, lapses) and
    Engram (guid, ordinal, state, due_at_iso, scheduled_days, reps, lapses, suspended).

    Anki stores a review card's due as days since the collection creation timestamp, while Engram
    stores an absolute date; for review cards (type 2) the two must name the same calendar day.
    Learning cards keep Anki's step due in seconds and Engram's own step cursor, so their timestamps
    are not compared (documented approximation 13).
    """
    states = {0: "new", 1: "learning", 2: "review", 3: "relearning"}
    src = {}
    for guid, ordinal, rtype, queue, due, ivl, reps, lapses in src_rows:
        src[(guid, int(ordinal))] = {
            "type": int(rtype), "queue": int(queue), "due": int(due), "ivl": int(ivl),
            "reps": int(reps), "lapses": int(lapses),
        }
    eng = {}
    for guid, ordinal, state, due_at, scheduled_days, reps, lapses, suspended in eng_rows:
        eng[(guid, int(ordinal))] = {
            "state": state, "due_at": due_at or "", "scheduled_days": int(scheduled_days or 0),
            "reps": int(reps or 0), "lapses": int(lapses or 0), "suspended": suspended == "t",
        }
    mismatched_state = []
    mismatched_counts = []
    mismatched_due = []
    explained = []
    for key, want in src.items():
        got = eng.get(key)
        if got is None:
            continue
        if key in local_review_keys:
            # The PoC (and later the cutover) graded a card outside the package: the state and the
            # counters moved on purpose, so the source row is not expected to match any more.
            explained.append({"guid": key[0], "ordinal": key[1]})
            continue
        if got["state"] != states.get(want["type"]):
            mismatched_state.append({"guid": key[0], "ordinal": key[1],
                                     "want": states.get(want["type"]), "got": got["state"]})
        if got["reps"] != want["reps"] or got["lapses"] != want["lapses"]:
            mismatched_counts.append({"guid": key[0], "ordinal": key[1],
                                      "want": [want["reps"], want["lapses"]],
                                      "got": [got["reps"], got["lapses"]]})
        if (want["queue"] == -1) != got["suspended"]:
            mismatched_state.append({"guid": key[0], "ordinal": key[1],
                                     "want_suspended": want["queue"] == -1, "got_suspended": got["suspended"]})
    import datetime

    for key, want in src.items():
        got = eng.get(key)
        if got is None or want["type"] != 2:
            continue
        due_day = datetime.datetime.fromtimestamp(crt, datetime.timezone.utc) + datetime.timedelta(days=want["due"])
        if got["due_at"][:10] != due_day.date().isoformat():
            mismatched_due.append({"guid": key[0], "ordinal": key[1],
                                   "want": due_day.date().isoformat(), "got": got["due_at"][:10]})
    return {
        "source_cards": len(src),
        "engram_cards": len(eng),
        "state_mismatches": capped(mismatched_state),
        "reps_lapses_mismatches": capped(mismatched_counts),
        "review_due_mismatches": capped(mismatched_due),
        "explained_by_local_reviews": capped(explained),
        "state_counts_source": {states[t]: sum(1 for v in src.values() if v["type"] == t) for t in states},
        "state_counts_engram": {s: sum(1 for v in eng.values() if v["state"] == s) for s in states.values()},
    }


def reconcile_media(src_names: list[list[str]], eng_rows: list[list[str]]) -> dict:
    src_size = {}
    case_changed = {}
    for name, size in src_names:
        src_size[name] = int(size)
        folded = name.lower()
        if folded != name:
            case_changed[name] = folded
    expected = {}
    for name, size in src_size.items():
        expected[case_changed.get(name, name)] = size
    media = {}
    names = {}
    for kind, a, b, c in eng_rows:
        if kind == "media":
            media[a] = {"bytes": int(b), "orphaned": c == "orphaned"}
        else:
            names[a] = c

    missing = sorted(n for n in expected if n not in names)
    extra = sorted(n for n in names if n not in expected)
    size_mismatch = []
    for name, want in expected.items():
        sha = names.get(name)
        if sha is None:
            continue
        got = media.get(sha, {}).get("bytes")
        if got != want:
            size_mismatch.append({"name": name, "want": want, "got": got})
    contents = len(media)
    content_bytes = sum(m["bytes"] for m in media.values())
    orphans = sorted(sha for sha, m in media.items() if m["orphaned"])
    orphan_names: dict[str, list[str]] = {}
    for name, sha in names.items():
        if sha in media and media[sha]["orphaned"]:
            orphan_names.setdefault(sha, []).append(name)
    return {
        "source_names": len(src_size),
        "source_bytes": sum(src_size.values()),
        "engram_names": len(names),
        "engram_contents": contents,
        "engram_content_bytes": content_bytes,
        "duplicate_content_names": len(names) - contents,
        "missing_names": capped(missing),
        "extra_names": capped(extra),
        "case_folded_names": capped([{"source": k, "engram": v, "collision": v in src_size and v != k}
                                     for k, v in case_changed.items()]),
        "size_mismatches": capped(size_mismatch),
        "orphans": {
            "contents": len(orphans),
            "bytes": sum(media[sha]["bytes"] for sha in orphans),
            "names": capped([{"sha256": sha, "bytes": media[sha]["bytes"],
                              "names": sorted(orphan_names.get(sha, []))[:5]} for sha in orphans]),
        },
    }


def compile_report(args) -> dict:
    src = read_json(args.source_json)
    eng = read_json(args.engram_json)
    src_cards = read_rows(args.source_cards)
    eng_cards = read_rows(args.engram_cards)
    src_revlog = read_rows(args.source_revlog)
    eng_reviews = read_rows(args.engram_reviews)
    src_states = read_rows(args.source_states)
    eng_states = read_rows(args.engram_states)
    src_media = read_rows(args.source_media)
    eng_media = read_rows(args.engram_media)
    import_reports = load_import_reports(args.import_report or [])

    report = Report()
    cards = reconcile_cards(src_cards, eng_cards)
    reviews = reconcile_reviews(src_revlog, eng_reviews)
    local_keys = {(row["guid"], row["ordinal"]) for row in reviews["local_review_cards"]}
    states = reconcile_states(src_states, eng_states, src["collection_crt"], local_keys)
    media = reconcile_media(src_media, eng_media)

    used_types = len(src["notetypes_used"])
    report.count("notes", src["notes"], eng["notes"], "equal" if src["notes"] == eng["notes"] else "unexplained")
    report.count("cards", src["cards"], eng["cards"], "equal" if src["cards"] == eng["cards"] else "unexplained")
    report.count("note types imported", used_types, len(eng["note_types"]),
                 "equal" if used_types == len(eng["note_types"]) else "unexplained",
                 "only note types a note references travel in the package")
    report.count("note types defined in source", src["notetypes_total"], len(eng["note_types"]), "mapped",
                 "unused definitions are dropped (approximation 2)")
    report.count("tags (distinct)", src["tags_distinct"], eng["tags_distinct"],
                 "equal" if src["tags_distinct"] == eng["tags_distinct"] else "unexplained")
    report.count("reviews (revlog rows)", src["revlog"], reviews["matched"],
                 "equal" if src["revlog"] == reviews["matched"] else "unexplained",
                 "one Engram review per usable revlog row; Engram may hold later local reviews")
    report.count("scheduling states", src["cards"], eng["card_states"],
                 "equal" if src["cards"] == eng["card_states"] else "unexplained")
    report.count("decks", len(src["decks"]) + len(src["decks_without_cards"]), len(eng["decks"]), "mapped",
                 "one Engram deck plus cards.deck_path; see deck_mapping")
    report.count("media names", src["media_names"], eng["media_names"],
                 "equal" if src["media_names"] == eng["media_names"] else "unexplained")
    report.count("media bytes", src["media_bytes"], eng["media_bytes"], "mapped",
                 "source total counts duplicated contents once per name")
    report.count("graves", src["graves"], 0, "dropped", "sync tombstones; the snapshot already excludes deleted rows")

    # ---- hidden duplicates and orphan rows -------------------------------------------------
    duplicates = {
        "notes_with_duplicate_external_ref": eng["notes_duplicate_external_ref"],
        "cards_with_duplicate_note_template": eng["cards_duplicate_note_template"],
        "reviews_with_duplicate_key": eng["reviews_duplicate_key"],
        "note_types_with_duplicate_identity": eng["note_type_duplicate_identity"],
        "notes_soft_deleted": eng["notes_soft_deleted"],
        "cards_soft_deleted": eng["cards_soft_deleted"],
        "notes_without_external_ref": eng["notes_without_external_ref"],
        "cards_without_note": eng["cards_without_note"],
        "cards_without_state": eng["cards_without_state"],
        "states_without_card": eng["states_without_card"],
        "reviews_without_card": eng["reviews_without_card"],
        "media_names_dangling": eng["media_names_dangling"],
        "media_without_name": eng["media_without_name"],
    }
    for name, value in duplicates.items():
        expected_zero = name not in ("media_without_name",)  # unnamed content is allowed; it is an orphan candidate
        if expected_zero:
            report.check(value == 0, f"duplicate/orphan row count {name}={value}, want 0")

    # ---- one-to-one content checks ---------------------------------------------------------
    report.check(cards["only_in_source"]["count"] == 0, f"cards missing in Engram: {cards['only_in_source']['count']}")
    report.check(cards["only_in_engram"]["count"] == 0, f"cards only in Engram: {cards['only_in_engram']['count']}")
    report.check(cards["source_duplicate_keys"]["count"] == 0, "source card keys are not unique")
    report.check(cards["engram_duplicate_keys"]["count"] == 0, "Engram card keys are not unique")
    report.check(cards["deck_mapping_not_a_function"]["count"] == 0, "an Anki deck spread over several Engram paths")
    report.check(cards["engram_targets_shared_by_several_anki_decks"]["count"] == 0,
                 "several Anki decks collapsed into one Engram deck_path")

    report.check(reviews["missing_in_engram"]["count"] == 0,
                 f"revlog rows missing in Engram: {reviews['missing_in_engram']['count']}")
    report.check(reviews["rating_mismatches"]["count"] == 0, "review rating differs from the revlog ease")
    report.check(reviews["derived_state_before_mismatches"]["count"] == 0,
                 "derived state_before differs from the documented rule")

    report.check(states["state_mismatches"]["count"] == 0,
                 f"card state mismatches: {states['state_mismatches']['count']}")
    report.check(states["reps_lapses_mismatches"]["count"] == 0,
                 f"reps/lapses mismatches: {states['reps_lapses_mismatches']['count']}")
    report.check(states["source_cards"] == eng["cards"], "not every Engram card has a state row")

    report.check(media["missing_names"]["count"] == 0, f"media names missing in Engram: {media['missing_names']['count']}")
    report.check(media["extra_names"]["count"] == 0, f"media names only in Engram: {media['extra_names']['count']}")
    report.check(media["size_mismatches"]["count"] == 0, f"media size mismatches: {media['size_mismatches']['count']}")

    # ---- note type notes counts -------------------------------------------------------------
    type_mismatch = []
    by_name = {t["name"]: t for t in eng["note_types"]}
    for nt in src["notetypes_used"]:
        got = by_name.get(nt["name"])
        if got is None:
            type_mismatch.append({"name": nt["name"], "want": nt["notes"], "got": None})
        elif got["notes"] != nt["notes"]:
            type_mismatch.append({"name": nt["name"], "want": nt["notes"], "got": got["notes"]})
    report.check(not type_mismatch, f"notes per note type differ: {len(type_mismatch)} types")

    # ---- import report consistency ---------------------------------------------------------
    import_checks = {}
    if "first" in import_reports:
        first = import_reports["first"]
        import_checks["first"] = {
            "notes_created": first.get("notes_created"),
            "cards_created": first.get("cards_created"),
            "media_new": first.get("media_new"),
            "reviews_applied": first.get("reviews_applied"),
            "note_types_pruned": first.get("note_types_pruned", 0),
            "counts_match": first.get("notes_created") == src["notes"]
            and first.get("cards_created") == src["cards"]
            and first.get("reviews_applied") == src["revlog"]
            and first.get("media_new") == media["engram_contents"]
            and first.get("note_types_pruned", 0) == 0,
        }
        report.check(import_checks["first"]["counts_match"], "first import report does not match the reconciled counts")
    if "reimport" in import_reports:
        again = import_reports["reimport"]
        changed = {
            "notes_created": again.get("notes_created"),
            "cards_created": again.get("cards_created"),
            "media_new": again.get("media_new"),
            "reviews_applied": again.get("reviews_applied"),
            "note_types_pruned": again.get("note_types_pruned", 0),
        }
        import_checks["reimport"] = {"changed": changed,
                                     "idempotent": all(v == 0 for v in changed.values())}
        report.check(import_checks["reimport"]["idempotent"], "re-import created rows (not idempotent)")

    top_deck = eng["decks"][0]["name"] if len(eng["decks"]) == 1 else ""
    navigation_loss = []
    mapped_paths = {}
    for row in cards["deck_mapping"]:
        for target in row["engram"]:
            path = target["deck_path"] or ""
            mapped_paths.setdefault(path, 0)
            mapped_paths[path] += row["cards"]
            if path and row["anki_deck"] != top_deck:
                navigation_loss.append({"anki_deck": row["anki_deck"], "engram": f"{target['deck']}::{path}"})
    for path_row in eng["deck_paths"]:
        want = mapped_paths.get(path_row["path"])
        if want is not None and path_row["cards"] != want:
            report.problems.append(
                f"deck_path {path_row['path'] or '<top>'}: {path_row['cards']} cards in Engram, {want} from the mapping")
    decks = {
        "engram_decks": eng["decks"],
        "engram_deck_paths": eng["deck_paths"],
        "mapping": cards["deck_mapping"],
        "navigation_loss": sorted(navigation_loss, key=lambda v: v["anki_deck"]),
        "top_deck": top_deck,
        "source_decks_without_cards": src["decks_without_cards"],
    }

    report.sections = {
        "cards": cards,
        "decks": decks,
        "reviews": reviews,
        "scheduling": states,
        "media": media,
        "note_types": {
            "source_used": src["notetypes_used"],
            "engram": sorted(eng["note_types"], key=lambda t: t["id"]),
            "note_count_mismatches": capped(type_mismatch),
            "duplicate_identity": eng["note_type_duplicate_identity"],
        },
        "duplicates": duplicates,
        "import_reports": import_checks,
        "source_facts": {
            "collection_crt": src["collection_crt"],
            "decks": src["decks"],
            "decks_without_cards": src["decks_without_cards"],
            "graves": src["graves"],
            "media_names_lowercased": src["media_names_lowercased"],
            "cards_filtered": src["cards_filtered"],
            "cards_suspended": src["cards_suspended"],
            "notes_multi_card": src["notes_multi_card"],
        },
    }
    return {
        "format": 1,
        "counts": report.counts,
        "sections": report.sections,
        "problems": sorted(report.problems),
        "status": "ok" if not report.problems else "mismatch",
    }


def render_markdown(report: dict) -> str:
    lines = ["# Anki → Engram reconciliation", ""]
    lines.append(f"Status: **{report['status']}** — {len(report['problems'])} unexplained gap(s).")
    lines += ["", "| what | Anki | Engram | verdict | note |", "|---|---:|---:|---|---|"]
    for row in report["counts"]:
        lines.append(f"| {row['what']} | {row['source']} | {row['engram']} | {row['verdict']} | {row['note']} |")

    decks = report["sections"]["decks"]
    lines += ["", "## Deck mapping (Anki decks → 1 Engram deck + `cards.deck_path`)", "",
              "| Anki deck | cards | Engram deck | `deck_path` |", "|---|---:|---|---|"]
    for row in decks["mapping"]:
        target = row["engram"][0]
        lines.append(f"| {row['anki_deck']} | {row['cards']} | {target['deck']} | {target['deck_path'] or '— (top deck)'} |")
    if decks["navigation_loss"]:
        lines += ["", "Anki top-level decks that became subdeck paths of another deck "
                      "(navigation is a label, not a browsable deck):", ""]
        for item in decks["navigation_loss"]:
            lines.append(f"* `{item['anki_deck']}` → `{item['engram']}`")

    reviews = report["sections"]["reviews"]
    lines += ["", "## Reviews", "",
              f"* revlog rows: {reviews['source_revlog']}",
              f"* matched one-to-one: {reviews['matched']}",
              f"* missing in Engram: {reviews['missing_in_engram']['count']}",
              f"* in Engram not from the revlog (local reviews): {reviews['in_engram_not_in_source']['count']}",
              f"* rating mismatches: {reviews['rating_mismatches']['count']}",
              f"* derived `state_before` mismatches: {reviews['derived_state_before_mismatches']['count']}"]

    states = report["sections"]["scheduling"]
    lines += ["", "## Scheduling states", "",
              "| state | Anki | Engram |", "|---|---:|---:|"]
    for state in ("new", "learning", "review", "relearning"):
        lines.append(f"| {state} | {states['state_counts_source'].get(state, 0)} | {states['state_counts_engram'].get(state, 0)} |")
    lines += ["", f"* cards graded locally after the import (state/counters moved on purpose): "
              f"{states['explained_by_local_reviews']['count']}",
              f"* state mismatches: {states['state_mismatches']['count']}",
              f"* reps/lapses mismatches: {states['reps_lapses_mismatches']['count']}",
              f"* review due-date mismatches: {states['review_due_mismatches']['count']}"]

    media = report["sections"]["media"]
    lines += ["", "## Media", "",
              f"* names: source {media['source_names']} / Engram {media['engram_names']}; "
              f"missing {media['missing_names']['count']}, extra {media['extra_names']['count']}",
              f"* contents: {media['engram_contents']} distinct sha256, {media['engram_content_bytes']} B "
              f"(source {media['source_bytes']} B over {media['source_names']} names)",
              f"* case-folded names: {media['case_folded_names']['count']}; size mismatches: {media['size_mismatches']['count']}",
              f"* contents Engram has marked orphaned: {media['orphans']['contents']} / {media['orphans']['bytes']} B "
              f"(the mark appears when the reclamation worker runs; 09_media_policy.sh computes the "
              f"unreferenced set independently and carries the policy)"]

    dup = report["sections"]["duplicates"]
    lines += ["", "## Hidden duplicates", ""]
    for name, value in dup.items():
        lines.append(f"* {name}: {value}")

    if report["problems"]:
        lines += ["", "## Unexplained gaps", ""]
        lines += [f"* {problem}" for problem in report["problems"]]
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source-json", required=True)
    ap.add_argument("--engram-json", required=True)
    ap.add_argument("--source-cards", required=True)
    ap.add_argument("--engram-cards", required=True)
    ap.add_argument("--source-revlog", required=True)
    ap.add_argument("--engram-reviews", required=True)
    ap.add_argument("--source-states", required=True)
    ap.add_argument("--engram-states", required=True)
    ap.add_argument("--source-media", required=True)
    ap.add_argument("--engram-media", required=True)
    ap.add_argument("--import-report", action="append", default=[], metavar="LABEL=PATH")
    ap.add_argument("--json-out", required=True)
    ap.add_argument("--markdown-out", required=True)
    ap.add_argument("--deck-map-out", default=None,
                    help="write the Anki deck -> Engram deck/deck_path mapping as JSON here")
    args = ap.parse_args()

    report = compile_report(args)
    Path(args.json_out).write_text(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
                                   encoding="utf-8")
    Path(args.markdown_out).write_text(render_markdown(report), encoding="utf-8")
    if args.deck_map_out:
        mapping = report["sections"]["decks"]["mapping"]
        payload = {
            "format": 1,
            "engram_deck": sorted({t["deck"] for row in mapping for t in row["engram"]}),
            "mapping": mapping,
            "engram_deck_paths": report["sections"]["decks"]["engram_deck_paths"],
            "navigation_loss": report["sections"]["decks"]["navigation_loss"],
            "collapsed_paths": report["sections"]["cards"]["engram_targets_shared_by_several_anki_decks"],
        }
        Path(args.deck_map_out).write_text(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
                                           encoding="utf-8")
    print(f"reconciliation: {report['status']} ({len(report['problems'])} unexplained)")
    print(f"  json:     {args.json_out}")
    print(f"  markdown: {args.markdown_out}")
    for problem in report["problems"]:
        print(f"  gap: {problem}", file=sys.stderr)
    return 0 if report["status"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
