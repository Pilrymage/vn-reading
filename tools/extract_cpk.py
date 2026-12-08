#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract entries from CRI CPK archives (ROBOTICS;NOTES ELITE).

Usage::

    python extract_cpk.py list  <archive.cpk> [pattern]
    python extract_cpk.py x     <archive.cpk> <dest-dir> [pattern]

Pattern is a fnmatch glob on the entry name (``*.msb``, ``RN01*``).
Entries stored as CRILAYLA are decompressed transparently.
"""
from __future__ import annotations

import fnmatch
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine_cpk import Cpk  # noqa: E402


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(__doc__)
        return 2
    cmd, archive = argv[1], argv[2]
    if cmd == "list":
        pattern = argv[3] if len(argv) > 3 else "*"
        cpk = Cpk(archive)
        hit = [e for e in cpk.entries if fnmatch.fnmatch(e["name"], pattern)]
        for e in hit:
            print(f'{e["id"]:4d} {e["size"]:>9d} {e["extract_size"]:>9d} '
                  f'{e["offset"]:#010x} {e["name"]}')
        print(f"-- {len(hit)}/{len(cpk.entries)} entries", file=sys.stderr)
        return 0
    if cmd == "x":
        dest = Path(argv[3])
        pattern = argv[4] if len(argv) > 4 else "*"
        cpk = Cpk(archive)
        n = 0
        for e in cpk.entries:
            if not fnmatch.fnmatch(e["name"], pattern):
                continue
            out = dest / e["name"]
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(cpk.read(e))
            n += 1
        print(f"extracted {n} entries -> {dest}")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
