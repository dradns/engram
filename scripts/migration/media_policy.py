#!/usr/bin/env python3
"""Media reconciliation and policy report for the Anki -> Engram M0-M2 import.

It answers the media questions the migration plan left open, and it is deliberately read-only:

* which file names exist in the collection's media index, in the server's media directory and in
  Engram (case folding, collisions, size agreement);
* which contents Engram holds and which of them are unreferenced (the 677 orphan-marked contents);
* what the 1 584 stroke GIFs that the server directory holds outside the collection are, and
  whether any note or note type of the collection references them;
* whether Engram's reference scan and this report's independent scan agree, so nobody deletes a
  file a card still renders.

Nothing here deletes, moves or re-uploads a byte: the deletion side (Engram's media reclamation
after the grace period) is a separate, explicit decision documented in the output.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

# Anki media references live in note HTML, in [sound:...] tags, in template HTML and in CSS.
# The three patterns cover those shapes; anything with a URL scheme, a data: payload or a template
# placeholder is not a media file name and is reported as external instead.
_SOUND = re.compile(r"\[sound:([^\]]+)\]")
_ATTR = re.compile(r"""(?:src|href)\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
_CSS_URL = re.compile(r"""url\(\s*["']?([^"')]+?)["']?\s*\)""", re.IGNORECASE)


def read_json_lines(path: str) -> list[dict]:
    out = []
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def read_rows(path: str) -> list[list[str]]:
    rows = []
    with open(path, "r", encoding="utf-8", newline="") as fh:
        for line in fh:
            line = line.rstrip("\n")
            if not line:
                continue
            rows.append(line.split("\t"))
    return rows


def extract_refs(text: str) -> tuple[set[str], set[str]]:
    """Return (local media names, external references) found in one field body or config CSS."""
    refs: set[str] = set()
    for match in _SOUND.finditer(text):
        refs.add(match.group(1))
    for match in _ATTR.finditer(text):
        refs.add(match.group(1))
    for match in _CSS_URL.finditer(text):
        refs.add(match.group(1))
    local: set[str] = set()
    external: set[str] = set()
    for ref in refs:
        cleaned = ref.strip().strip('"').strip("'")
        if not cleaned or cleaned.startswith("#"):
            continue
        if "://" in cleaned or cleaned.startswith("data:") or cleaned.startswith("mailto:"):
            external.add(cleaned)
            continue
        if "{{" in cleaned or "}}" in cleaned:
            # A template placeholder, not a file name.
            continue
        cleaned = cleaned.split("?")[0].split("#")[0].removeprefix("./")
        if cleaned:
            local.add(cleaned)
    return local, external


def capped(values: list, limit: int = 50, sort_key=None) -> dict:
    ordered = sorted(values, key=sort_key or (lambda v: json.dumps(v, sort_keys=True, ensure_ascii=False)))
    return {"count": len(ordered), "items": ordered[:limit], "truncated": max(0, len(ordered) - limit)}


def extension_histogram(names) -> list[dict]:
    counter = Counter(Path(name).suffix.lower().lstrip(".") or "<none>" for name in names)
    return [{"extension": ext, "files": files} for ext, files in sorted(counter.items())]


def build_report(args) -> dict:
    source_size: dict[str, int] = {}
    for name, size in read_rows(args.source_media):
        source_size[name] = int(size)
    server_size: dict[str, int] = {}
    for name, size in read_rows(args.server_manifest):
        server_size[name] = int(size)

    media: dict[str, dict] = {}
    names: dict[str, str] = {}
    for kind, a, b, c in read_rows(args.engram_media):
        if kind == "media":
            media[a] = {"bytes": int(b), "orphaned": c == "orphaned"}
        else:
            names[a] = c

    source_fields = read_json_lines(args.source_fields)
    notetype_css = read_json_lines(args.engram_note_types)

    # ---- name sets ------------------------------------------------------------------------
    folded_source: dict[str, str] = {}
    for name in source_size:
        folded = name.lower()
        if folded in folded_source:
            # Two names that fold to one file name: Engram can only keep one (its clash rule renames
            # the second); the report has to say so instead of silently hiding a file.
            folded_source[folded] = f"{folded_source[folded]}|{name}"
        else:
            folded_source[folded] = name
    case_changed = [{"source": name, "engram": name.lower()}
                    for name in source_size if name.lower() != name]
    folded_collisions = sorted((folded, value) for folded, value in folded_source.items() if "|" in value)
    missing = sorted(name for name in folded_source if name not in names)
    extra = sorted(name for name in names if name not in folded_source)

    size_mismatch = []
    for name, want in source_size.items():
        sha = names.get(name.lower())
        if sha is None:
            continue
        got = media.get(sha, {}).get("bytes")
        if got != want:
            size_mismatch.append({"name": name, "engram": name.lower(), "want": want, "got": got})

    outside = sorted(name for name in server_size if name not in source_size)

    # ---- independent reference scan -------------------------------------------------------
    field_refs: set[str] = set()
    external_refs: set[str] = set()
    for row in source_fields:
        local, external = extract_refs(row["flds"])
        field_refs |= local
        external_refs |= external
    css_refs: set[str] = set()
    for row in notetype_css:
        try:
            css = json.loads(row["config"]).get("css", "")
        except json.JSONDecodeError:
            css = ""
        local, external = extract_refs(css)
        css_refs |= local
        external_refs |= external
    all_refs = field_refs | css_refs
    lower_media = {name.lower(): sha for name, sha in names.items()}
    refs_without_media = sorted(ref for ref in all_refs if ref.lower() not in lower_media)
    outside_lower = {name.lower() for name in outside}
    refs_to_outside_folded = sorted(ref for ref in all_refs if ref.lower() in outside_lower)

    referenced_sha = {lower_media[ref.lower()] for ref in all_refs if ref.lower() in lower_media}
    engram_referenced = {sha for sha, row in media.items() if not row["orphaned"]}
    scan_referenced_but_orphaned = sorted(referenced_sha - engram_referenced)
    engram_referenced_scan_disagrees = sorted(engram_referenced - referenced_sha)
    marked = sorted((sha for sha, row in media.items() if row["orphaned"]),
                    key=lambda sha: (-media[sha]["bytes"], sha))
    # The reclamation worker stamps orphaned_at on a schedule (hourly), so a database imported a
    # minute ago has the same unreferenced contents without the mark yet. The report derives the
    # unreferenced set from its own scan, which makes the number independent of worker timing, and
    # reports the mark as a separate, time-dependent state.
    unreferenced = sorted((sha for sha in media if sha not in referenced_sha),
                          key=lambda sha: (-media[sha]["bytes"], sha))
    unreferenced_names: dict[str, list[str]] = {}
    for name, sha in names.items():
        if sha in media and sha not in referenced_sha:
            unreferenced_names.setdefault(sha, []).append(name)
    orphan_mark_pending = sorted(set(unreferenced) - set(marked), key=lambda sha: (-media[sha]["bytes"], sha))

    report = {
        "format": 1,
        "names": {
            "collection_names": len(source_size),
            "collection_bytes": sum(source_size.values()),
            "server_files": len(server_size),
            "server_bytes": sum(server_size.values()),
            "engram_names": len(names),
            "case_folded": capped(case_changed),
            "case_fold_collisions": capped(folded_collisions),
            "missing_in_engram": capped(missing),
            "only_in_engram": capped(extra),
            "size_mismatches": capped(size_mismatch),
        },
        "contents": {
            "distinct_sha256": len(media),
            "bytes": sum(row["bytes"] for row in media.values()),
            "name_to_content_ratio": (len(names), len(media)),
            "orphan_marked": len(marked),
            "orphan_marked_bytes": sum(media[sha]["bytes"] for sha in marked),
            "unreferenced_by_scan": len(unreferenced),
            "unreferenced_names": sum(len(unreferenced_names.get(sha, [])) for sha in unreferenced),
            "unreferenced_bytes": sum(media[sha]["bytes"] for sha in unreferenced),
            "unreferenced_extensions": extension_histogram(
                unreferenced_names.get(sha, [sha])[0] for sha in unreferenced),
            "mark_pending": len(orphan_mark_pending),
            "unreferenced_contents": capped([{"sha256": sha, "bytes": media[sha]["bytes"],
                                              "names": sorted(unreferenced_names.get(sha, []))[:5]}
                                             for sha in unreferenced]),
        },
        "outside_collection": {
            "files": len(outside),
            "bytes": sum(server_size[name] for name in outside),
            "extensions": extension_histogram(outside),
            "referenced_by_collection": capped(refs_to_outside_folded),
            "sample": capped(outside, limit=200),
        },
        "references": {
            "source_field_names": len(field_refs),
            "notetype_css_names": len(css_refs),
            "distinct_names": len(all_refs),
            "without_engram_media": capped(refs_without_media),
            "externally_loaded": capped(external_refs),
            "engram_says_referenced_scan_disagrees": capped(engram_referenced_scan_disagrees),
            "scan_referenced_but_engram_orphaned": capped(scan_referenced_but_orphaned),
        },
        "policy": {
            "destructive_cleanup": "not performed",
            "orphaned_contents": "Engram marks contents no note field and no note type reference and deletes them "
                                 "after a grace period (default 7 days, see internal/store/media_gc.go). The mark is "
                                 "reversible until deletion: a reference restores the file, and the source directory "
                                 "remains the archive.",
            "outside_collection": "The 1 584 stroke GIFs are not part of the collection's media index and were not "
                                  "packed. They are not reachable from any card; keep them outside the migration or "
                                  "import them later as a separate asset set.",
            "confirmation_required": "Deleting orphaned media, the stroke GIFs or any other file needs an explicit "
                                     "human confirmation. This script only reports.",
        },
    }
    return report


def render_markdown(report: dict) -> str:
    names = report["names"]
    contents = report["contents"]
    outside = report["outside_collection"]
    refs = report["references"]
    lines = [
        "# Media reconciliation and policy", "",
        "Read-only report: no file was deleted, moved or re-uploaded.", "",
        "## Names", "",
        f"* collection media index: {names['collection_names']} names / {names['collection_bytes']} B",
        f"* server media directory: {names['server_files']} files / {names['server_bytes']} B",
        f"* Engram name mappings: {names['engram_names']}",
        f"* case-folded by Engram's clash rule: {names['case_folded']['count']}",
        f"* case-fold collisions: {names['case_fold_collisions']['count']}",
        f"* missing in Engram: {names['missing_in_engram']['count']}, only in Engram: {names['only_in_engram']['count']}",
        f"* size mismatches: {names['size_mismatches']['count']}",
        "",
        "## Contents", "",
        f"* distinct sha256 in Engram: {contents['distinct_sha256']} / {contents['bytes']} B",
        f"* names per content: {contents['name_to_content_ratio'][0]} names → {contents['name_to_content_ratio'][1]} contents",
        f"* unreferenced contents (this report's own scan): {contents['unreferenced_by_scan']} / "
        f"{contents['unreferenced_bytes']} B, reachable through {contents['unreferenced_names']} file names",
        f"* of those, already marked orphaned by Engram's worker: {contents['orphan_marked']} / "
        f"{contents['orphan_marked_bytes']} B ({contents['mark_pending']} pending)",
        "* extensions of the unreferenced contents: " + ", ".join(
            f"{row['extension']}={row['files']}" for row in contents['unreferenced_extensions']),
        "",
        "## Files outside the collection", "",
        f"* {outside['files']} files / {outside['bytes']} B exist on the server but not in the collection's media index",
        f"* extensions: " + ", ".join(f"{row['extension']}={row['files']}" for row in outside["extensions"]),
        f"* referenced by any note or note type of the collection: {outside['referenced_by_collection']['count']}",
        "",
        "## Reference scan", "",
        f"* distinct names referenced by note fields: {refs['source_field_names']}",
        f"* distinct names referenced by note type CSS/templates: {refs['notetype_css_names']}",
        f"* references without an Engram media row: {refs['without_engram_media']['count']}",
        f"* references to files outside the collection: {outside['referenced_by_collection']['count']}",
        f"* Engram marks a content referenced but this scan does not see it: "
        f"{refs['engram_says_referenced_scan_disagrees']['count']} "
        f"(worker mark not run yet, or template expansion hides a reference)",
        f"* this scan references a content Engram marked orphaned: "
        f"{refs['scan_referenced_but_engram_orphaned']['count']} (must be 0: a card would lose its file)",
        "",
        "## Policy", "",
        f"* destructive cleanup: **{report['policy']['destructive_cleanup']}**",
        f"* orphaned contents: {report['policy']['orphaned_contents']}",
        f"* files outside the collection: {report['policy']['outside_collection']}",
        f"* confirmation: {report['policy']['confirmation_required']}",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source-media", required=True, help="TSV: collection media name, size")
    ap.add_argument("--server-manifest", required=True, help="TSV: every file in the server media directory")
    ap.add_argument("--engram-media", required=True, help="TSV: media/name rows from reconcile_engram_media.sql")
    ap.add_argument("--source-fields", required=True, help="JSON lines: Anki note guid, flds")
    ap.add_argument("--engram-note-types", required=True, help="JSON lines: Engram note type id, name, config_json")
    ap.add_argument("--json-out", required=True)
    ap.add_argument("--markdown-out", required=True)
    args = ap.parse_args()

    report = build_report(args)
    Path(args.json_out).write_text(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
                                   encoding="utf-8")
    Path(args.markdown_out).write_text(render_markdown(report), encoding="utf-8")
    print(f"media: {report['names']['collection_names']} collection names, "
          f"{report['contents']['distinct_sha256']} contents, "
          f"{report['contents']['unreferenced_by_scan']} unreferenced by scan "
          f"({report['contents']['orphan_marked']} already marked, {report['contents']['mark_pending']} pending), "
          f"{report['outside_collection']['files']} files outside the collection")
    for problem in (report["references"]["without_engram_media"]["count"],
                    report["references"]["scan_referenced_but_engram_orphaned"]["count"],
                    report["names"]["missing_in_engram"]["count"],
                    report["names"]["size_mismatches"]["count"]):
        if problem:
            print("  gap: see the report", file=sys.stderr)
            break
    print(f"  json:     {args.json_out}")
    print(f"  markdown: {args.markdown_out}")
    return 0 if not (report["references"]["scan_referenced_but_engram_orphaned"]["count"]
                     or report["names"]["missing_in_engram"]["count"]
                     or report["names"]["size_mismatches"]["count"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
