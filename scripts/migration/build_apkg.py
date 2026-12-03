#!/usr/bin/env python3
"""Build an .apkg from a schema-18 Anki collection exported as CSV.

The M0-M2 PoC reads the production snapshot through a PostgreSQL restore of
Anki's schema-18 layout (`anki_compat` schema).  This script turns those rows
into a **modern** Anki deck package (meta version 3, zstd-compressed
`collection.anki21b`, zstd-compressed media table) because that is the layout
Engram's importer understands best: note types, templates, decks and deck
configs are carried as the original protobuf blobs, so nothing is re-encoded
on the way in.

Input: a staging directory with one CSV per table, bytea columns already
rendered as hex by psql (see 02_build_apkg.sh).  Output: one .apkg plus a JSON
build report.

Only the Python standard library is used (Python 3.14+ for compression.zstd;
on older interpreters set ZSTD_BIN to the zstd CLI instead).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

# notes.flds carries templates and inline HTML; some rows are >128 KiB, which is
# the csv module's default field cap.
csv.field_size_limit(sys.maxsize)

# ---------------------------------------------------------------------------
# protobuf wire helpers (only what the package needs)

def _varint(value: int) -> bytes:
    out = bytearray()
    while True:
        b = value & 0x7F
        value >>= 7
        if value:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _field_bytes(num: int, payload: bytes) -> bytes:
    return _varint((num << 3) | 2) + _varint(len(payload)) + payload


def _field_varint(num: int, value: int) -> bytes:
    return _varint(num << 3) + _varint(value)


def meta_protobuf(version: int = 3) -> bytes:
    """anki.import_export.PackageMetadata: version is field 1."""
    return _field_varint(1, version)


def media_protobuf(entries: list[dict]) -> bytes:
    """anki.import_export.MediaEntries{entries=1} of MediaEntry{name,size,sha1}."""

    def entry(e: dict) -> bytes:
        body = _field_bytes(1, e["name"].encode("utf-8"))
        body += _field_varint(2, e["size"])
        body += _field_bytes(3, e["sha1"])
        return body

    return b"".join(_field_bytes(1, entry(e)) for e in entries)


# ---------------------------------------------------------------------------
# zstd

def make_zstd(level: int = 3):
    try:
        from compression import zstd  # Python 3.14+

        def compress(data: bytes) -> bytes:
            return zstd.compress(data, level=level)

        return compress
    except ImportError:
        pass

    cli = os.environ.get("ZSTD_BIN") or shutil.which("zstd")
    if not cli:
        raise SystemExit("zstd is required: use Python 3.14+ (compression.zstd) or set ZSTD_BIN")

    def compress(data: bytes) -> bytes:
        proc = subprocess.run([cli, "-q", "-c", f"-{level}"], input=data, stdout=subprocess.PIPE, check=True)
        return proc.stdout

    return compress


# ---------------------------------------------------------------------------
# CSV staging

def read_csv(staging: Path, name: str) -> list[dict]:
    path = staging / f"{name}.csv"
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def hx(row: dict, key: str) -> bytes | None:
    """hex → BLOB; an empty hex string is an empty message (e.g. DeckCommon), not NULL."""
    raw = row.get(key)
    if raw is None:
        return None
    return bytes.fromhex(raw)


def as_int(row: dict, key: str) -> int:
    raw = row.get(key)
    if raw is None or raw == "":
        return 0
    return int(raw)


# ---------------------------------------------------------------------------
# SQLite schema 18

SCHEMA = """
CREATE TABLE col (id integer primary key, crt integer not null, mod integer not null,
  scm integer not null, ver integer not null, dty integer not null, usn integer not null,
  ls integer not null, conf text not null, models text not null, decks text not null,
  dconf text not null, tags text not null);
CREATE TABLE notes (id integer primary key, guid text not null, mid integer not null,
  mod integer not null, usn integer not null, tags text not null, flds text not null,
  sfld text not null, csum integer not null, flags integer not null, data text not null);
CREATE TABLE cards (id integer primary key, nid integer not null, did integer not null,
  ord integer not null, mod integer not null, usn integer not null, type integer not null,
  queue integer not null, due integer not null, ivl integer not null, factor integer not null,
  reps integer not null, lapses integer not null, left integer not null, odue integer not null,
  odid integer not null, flags integer not null, data text not null);
CREATE TABLE revlog (id integer primary key, cid integer not null, usn integer not null,
  ease integer not null, ivl integer not null, lastIvl integer not null, factor integer not null,
  "time" integer not null, type integer not null);
CREATE TABLE graves (usn integer not null, oid integer not null, type integer not null);
CREATE TABLE notetypes (id integer primary key, name text not null, mtime_secs integer not null,
  usn integer not null, config blob not null);
CREATE TABLE fields (ntid integer not null, ord integer not null, name text not null,
  config blob not null, primary key (ntid, ord));
CREATE TABLE templates (ntid integer not null, ord integer not null, name text not null,
  mtime_secs integer not null, usn integer not null, config blob not null,
  primary key (ntid, ord));
CREATE TABLE decks (id integer primary key, name text not null, mtime_secs integer not null,
  usn integer not null, common blob not null, kind blob not null);
CREATE TABLE deck_config (id integer primary key, name text not null, mtime_secs integer not null,
  usn integer not null, config blob not null);
CREATE TABLE config (key text not null primary key, usn integer not null,
  mtime_secs integer not null, val blob not null);
CREATE TABLE tags (tag text not null primary key, usn integer not null,
  collapsed integer not null, config blob);
"""


def build_collection(staging: Path, target: Path) -> dict:
    """Write the schema-18 SQLite collection and return its row counts."""
    if target.exists():
        target.unlink()
    db = sqlite3.connect(target)
    try:
        db.executescript(SCHEMA)
        counts = {}

        col = read_csv(staging, "col")
        if len(col) != 1:
            raise SystemExit(f"col.csv must hold exactly one row, got {len(col)}")
        c = col[0]
        db.execute(
            "INSERT INTO col VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (as_int(c, "id"), as_int(c, "crt"), as_int(c, "mod"), as_int(c, "scm"),
             as_int(c, "ver"), as_int(c, "dty"), as_int(c, "usn"), as_int(c, "ls"),
             c.get("conf", ""), c.get("models", ""), c.get("decks", ""),
             c.get("dconf", ""), c.get("tags", "")),
        )

        rows = read_csv(staging, "notetypes")
        for r in rows:
            db.execute("INSERT INTO notetypes VALUES (?,?,?,?,?)",
                       (as_int(r, "id"), r["name"], as_int(r, "mtime_secs"), as_int(r, "usn"), hx(r, "config_hex")))
        counts["notetypes"] = len(rows)

        rows = read_csv(staging, "fields")
        for r in rows:
            db.execute("INSERT INTO fields VALUES (?,?,?,?)",
                       (as_int(r, "ntid"), as_int(r, "ord"), r["name"], hx(r, "config_hex")))
        counts["fields"] = len(rows)

        rows = read_csv(staging, "templates")
        for r in rows:
            db.execute("INSERT INTO templates VALUES (?,?,?,?,?,?)",
                       (as_int(r, "ntid"), as_int(r, "ord"), r["name"], as_int(r, "mtime_secs"),
                        as_int(r, "usn"), hx(r, "config_hex")))
        counts["templates"] = len(rows)

        rows = read_csv(staging, "decks")
        for r in rows:
            db.execute("INSERT INTO decks VALUES (?,?,?,?,?,?)",
                       (as_int(r, "id"), r["name"], as_int(r, "mtime_secs"), as_int(r, "usn"),
                        hx(r, "common_hex"), hx(r, "kind_hex")))
        counts["decks"] = len(rows)

        rows = read_csv(staging, "deck_config")
        for r in rows:
            db.execute("INSERT INTO deck_config VALUES (?,?,?,?,?)",
                       (as_int(r, "id"), r["name"], as_int(r, "mtime_secs"), as_int(r, "usn"), hx(r, "config_hex")))
        counts["deck_config"] = len(rows)

        rows = read_csv(staging, "notes")
        for r in rows:
            db.execute("INSERT INTO notes VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                       (as_int(r, "id"), r["guid"], as_int(r, "mid"), as_int(r, "mod"), as_int(r, "usn"),
                        r["tags"], r["flds"], r["sfld"], as_int(r, "csum"), as_int(r, "flags"),
                        r.get("data", "")))
        counts["notes"] = len(rows)

        rows = read_csv(staging, "cards")
        for r in rows:
            db.execute("INSERT INTO cards VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (as_int(r, "id"), as_int(r, "nid"), as_int(r, "did"), as_int(r, "ord"),
                        as_int(r, "mod"), as_int(r, "usn"), as_int(r, "type"), as_int(r, "queue"),
                        as_int(r, "due"), as_int(r, "ivl"), as_int(r, "factor"), as_int(r, "reps"),
                        as_int(r, "lapses"), as_int(r, "left"), as_int(r, "odue"), as_int(r, "odid"),
                        as_int(r, "flags"), r.get("data", "")))
        counts["cards"] = len(rows)

        rows = read_csv(staging, "revlog")
        for r in rows:
            db.execute('INSERT INTO revlog VALUES (?,?,?,?,?,?,?,?,?)',
                       (as_int(r, "id"), as_int(r, "cid"), as_int(r, "usn"), as_int(r, "ease"),
                        as_int(r, "ivl"), as_int(r, "lastivl"), as_int(r, "factor"),
                        as_int(r, "time"), as_int(r, "type")))
        counts["revlog"] = len(rows)

        rows = read_csv(staging, "graves")
        for r in rows:
            db.execute("INSERT INTO graves VALUES (?,?,?)",
                       (as_int(r, "usn"), as_int(r, "oid"), as_int(r, "type")))
        counts["graves"] = len(rows)

        rows = read_csv(staging, "config")
        for r in rows:
            db.execute("INSERT INTO config VALUES (?,?,?,?)",
                       (r["key"], as_int(r, "usn"), as_int(r, "mtime_secs"), hx(r, "val_hex")))
        counts["config"] = len(rows)

        rows = read_csv(staging, "tags")
        for r in rows:
            db.execute("INSERT INTO tags VALUES (?,?,?,?)",
                       (r["tag"], as_int(r, "usn"), 1 if r.get("collapsed") in ("t", "true", "1") else 0,
                        hx(r, "config_hex")))
        counts["tags"] = len(rows)

        db.commit()
        db.execute("VACUUM")
    finally:
        db.close()
    return counts


# ---------------------------------------------------------------------------
# media

def iter_media(media_dir: Path, names: list[str] | None) -> list[str]:
    """Names to pack: an explicit list, else every regular file in media_dir."""
    if names is not None:
        return sorted(n for n in names if (media_dir / n).is_file())
    out = []
    for entry in os.scandir(media_dir):
        if entry.is_file() and not entry.name.startswith("._"):
            out.append(entry.name)
    return sorted(out)


def pack_media(zf: zipfile.ZipFile, media_dir: Path, names: list[str], compress, report: dict) -> None:
    entries = []
    for i, name in enumerate(names):
        data = (media_dir / name).read_bytes()
        entry = {
            "name": name,
            "size": len(data),
            "sha1": hashlib.sha1(data).digest(),
        }
        entries.append(entry)
        zf.writestr(zipfile.ZipInfo(str(i), date_time=(1980, 1, 1, 0, 0, 0)), compress(data), zipfile.ZIP_STORED)
        if (i + 1) % 2000 == 0:
            print(f"  media {i + 1}/{len(names)}", file=sys.stderr)
    report["media_entries"] = len(entries)
    report["media_bytes"] = sum(e["size"] for e in entries)
    report["zip_media_bytes"] = sum(zf.getinfo(str(i)).compress_size for i in range(len(entries)))
    report.setdefault("_media_table", media_protobuf(entries))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--staging", required=True, type=Path, help="directory with the CSV exports")
    ap.add_argument("--out", required=True, type=Path, help="output .apkg path")
    ap.add_argument("--media-dir", type=Path, default=None, help="directory holding media bytes")
    ap.add_argument("--media-list", type=Path, default=None,
                    help="file with one media name per line; only these are packed (subset PoC runs)")
    ap.add_argument("--no-media", action="store_true", help="build a collection-only package")
    ap.add_argument("--report", type=Path, default=None, help="write the build report JSON here")
    args = ap.parse_args()

    started = time.time()
    workdir = Path(tempfile.mkdtemp(prefix="apkg-build-"))
    collection = workdir / "collection.anki21b"
    report: dict = {"staging": str(args.staging), "out": str(args.out)}

    try:
        report["counts"] = build_collection(args.staging, collection)
        report["collection_bytes"] = collection.stat().st_size

        compress = make_zstd()
        args.out.parent.mkdir(parents=True, exist_ok=True)
        names: list[str] = []
        if not args.no_media:
            if args.media_dir is None:
                raise SystemExit("--media-dir is required unless --no-media is set")
            listed = None
            if args.media_list is not None:
                listed = [ln.strip() for ln in args.media_list.read_text(encoding="utf-8").splitlines() if ln.strip()]
            names = iter_media(args.media_dir, listed)
            if listed is not None:
                report["media_listed_missing"] = len(set(listed) - set(names))

        with zipfile.ZipFile(args.out, "w", zipfile.ZIP_STORED, allowZip64=True) as zf:
            if names:
                pack_media(zf, args.media_dir, names, compress, report)
            zf.writestr(zipfile.ZipInfo("collection.anki21b", date_time=(1980, 1, 1, 0, 0, 0)),
                        compress(collection.read_bytes()), zipfile.ZIP_STORED)
            if names:
                zf.writestr(zipfile.ZipInfo("media", date_time=(1980, 1, 1, 0, 0, 0)),
                            compress(report.pop("_media_table")), zipfile.ZIP_STORED)
            zf.writestr(zipfile.ZipInfo("meta", date_time=(1980, 1, 1, 0, 0, 0)),
                        meta_protobuf(3), zipfile.ZIP_STORED)

        report["media_count"] = len(names)
        report["package_bytes"] = args.out.stat().st_size
        report["seconds"] = round(time.time() - started, 1)
        print(json.dumps(report, indent=2, sort_keys=True))
        if args.report:
            args.report.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
