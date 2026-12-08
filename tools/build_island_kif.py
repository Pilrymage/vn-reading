#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""List the KIF entry table of ISLAND's scene archives (`scene.int`, `cnscene.int`).

`scene.int` is the untouched Japanese archive; if its entry table is not
encrypted it gives the real scenario file names **and their on-disk order**,
which is what the scene grouping needs (the Chinese `cnscene.int` scrambles
names).  Read-only.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from engine_misc_cs2_kif import kif_entries  # noqa: E402

BASE = Path(r"F:\Galgame\_extract\025-Island\ISLAND")


def main() -> int:
    for fname in ("scene.int", "cnscene.int"):
        p = BASE / fname
        raw = p.read_bytes()
        print(f"== {fname}  {len(raw):,} bytes  magic={raw[:8]!r}")
        try:
            entries = kif_entries(raw)
        except Exception as exc:  # noqa: BLE001
            print("   kif_entries failed:", exc)
            continue
        print(f"   entries={len(entries)}")
        for i, (name, off, size) in enumerate(entries[:12]):
            print(f"    [{i}] {name!r:40s} off={off:#010x} size={size}")
        if len(entries) > 12:
            print("    ...")
            for i, (name, off, size) in enumerate(entries[-4:], start=len(entries) - 4):
                print(f"    [{i}] {name!r:40s} off={off:#010x} size={size}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
