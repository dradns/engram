#!/usr/bin/env python3
"""Compare media bytes on disk with Engram's media table.

Engram stores media content-addressed by sha256, so the strongest check is a
set comparison: every file the collection references must be present with the
same digest and size, and Engram must hold nothing extra.

Usage:
    media_verify.py <media-dir> <engram-media.tsv> [names.txt]

engram-media.tsv is `sha256<TAB>bytes` from the `media` table; names.txt is the
`name<TAB>sha256` mapping from `media_names` when the filename side matters.
"""

from __future__ import annotations

import hashlib
import os
import sys


def local_digests(media_dir: str) -> dict[str, int]:
    digests: dict[str, int] = {}
    for entry in os.scandir(media_dir):
        if not entry.is_file() or entry.name.startswith("._"):
            continue
        h = hashlib.sha256()
        with open(entry.path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        digests[h.hexdigest()] = entry.stat().st_size
    return digests


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__, file=sys.stderr)
        return 2
    media_dir, table_path = sys.argv[1], sys.argv[2]

    local = local_digests(media_dir)
    remote: dict[str, int] = {}
    with open(table_path, encoding="utf-8") as fh:
        for line in fh:
            parts = line.rstrip("\n").split("\t")
            if len(parts) == 2:
                remote[parts[0]] = int(parts[1])

    only_local = set(local) - set(remote)
    only_remote = set(remote) - set(local)
    size_diff = {d for d in set(local) & set(remote) if local[d] != remote[d]}

    print(f"local files        {len(local):>7}  {sum(local.values()):>13} bytes")
    print(f"engram media rows  {len(remote):>7}  {sum(remote.values()):>13} bytes")
    print(f"only local         {len(only_local):>7}")
    print(f"only in engram     {len(only_remote):>7}")
    print(f"size mismatches    {len(size_diff):>7}")
    if only_local:
        print("  examples only local:", sorted(only_local)[:3])
    if only_remote:
        print("  examples only engram:", sorted(only_remote)[:3])
    if size_diff:
        print("  examples size diff:", sorted(size_diff)[:3])
    ok = not only_local and not only_remote and not size_diff
    print("media bytes match:" , "YES" if ok else "NO")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
