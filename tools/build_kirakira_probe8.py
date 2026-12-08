#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Read-only probe #8: amain control flow around a180 -> dmain / a190, and
the a4xx heroine census (which ending arc is which)."""
from __future__ import annotations

import re
import struct
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import engine_arc_dsc as D  # noqa: E402
import engine_arc_bgi_text as T  # noqa: E402
from engine_arc_bgi import read_bgi  # noqa: E402
from extract_arc_bgi import GAME, clean, is_label  # noqa: E402

ARC = GAME / "data01000.arc"
NAMES = ["きらり", "千絵", "樫原", "紗理奈", "舞", "美雪", "恩田", "屋代", "智",
         "村上", "殿谷", "八木原", "美佳"]


def dump_words(d: bytes, a: int, b: int) -> None:
    print(f"  bytes 0x{a:x}..0x{b:x}")
    for off in range(a, b, 4):
        w = d[off:off + 4]
        u16 = struct.unpack("<H", w[:2])[0]
        u32 = struct.unpack("<I", w)[0]
        tag = ""
        if w[:4] == b"\x03\x00\x00\x00":
            tag = "PUSH-STR"
        elif u32 < 0x10000:
            tag = f"u16={u16}"
        print(f"   0x{off:04x}: {w.hex(' ')}  u32={u32:#010x} {tag}")


def main() -> None:
    tab = read_bgi(ARC)
    if sys.argv[1:2] == ["code"]:
        d = D.decompress(tab["amain"])
        dump_words(d, 0x440, 0x570)
        return
    print("### a4xx census")
    for fam, names in [("a1-3", [f"a{i}" for i in range(10, 320, 10)] + ["a041", "a155"]),
                       ("a4", ["a410", "a420", "a430", "a440", "a450", "a460",
                               "a470", "a480", "a490"])]:
        c = Counter()
        chars = 0
        for n in names:
            if n not in tab:
                continue
            d = D.decompress(tab[n])
            tbl = T.table_offset(d)
            if not tbl:
                continue
            for s in T.references(d, tbl, T.split_table(d, tbl)):
                if is_label(s.strip()):
                    continue
                chars += len(clean(s))
                for x in NAMES:
                    if x in s:
                        c[x] += 1
        print(f"  {fam}: chars={chars}")
        print("   ", dict(c.most_common(10)))
    print()
    print("### a490 / a310 tail (prose only)")
    for n in ["a490", "a310"]:
        d = D.decompress(tab[n])
        tbl = T.table_offset(d)
        ls = [s for s in T.references(d, tbl, T.split_table(d, tbl))
              if not is_label(s.strip())]
        print(f"  -- {n}: {len(ls)} prose / {sum(len(x) for x in ls)} chars")
        for s in ls[-8:]:
            print("      ", clean(s)[:78])
    print()
    print("### first prose of a410 vs tail of a180")
    for n in ["a410", "a180"]:
        d = D.decompress(tab[n])
        tbl = T.table_offset(d)
        ls = [s for s in T.references(d, tbl, T.split_table(d, tbl))
              if not is_label(s.strip())]
        head = ls[:5] if n == "a410" else ls[-5:]
        print(f"  -- {n} {'head' if n == 'a410' else 'tail'}")
        for s in head:
            print("      ", clean(s)[:78])
    print()
    print("### 恩田 scenes (which scripts)")
    hits = Counter()
    for n in tab:
        d = D.decompress(tab[n])
        tbl = T.table_offset(d)
        if not tbl:
            continue
        for s in T.references(d, tbl, T.split_table(d, tbl)):
            if "恩田" in s:
                hits[n] += 1
    print("  ", hits.most_common(12))


if __name__ == "__main__":
    main()
