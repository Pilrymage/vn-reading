#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Read-only probe #6: 080 endings, gallery titles, duplicate blocks, main code order."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import engine_arc_dsc as D  # noqa: E402
import engine_arc_bgi_text as T  # noqa: E402
from engine_arc_bgi import read_bgi  # noqa: E402
from extract_arc_bgi import GAME, ROOT  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
REC = DATA / "nitro_records" / f"{ROOT}.json"
ARC = GAME / "data01000.arc"
ASCII_RUN = re.compile(rb"[\x20-\x7e]{2,}")


def lines_of(tab: dict[str, bytes], name: str) -> list[str]:
    d = D.decompress(tab[name])
    tbl = T.table_offset(d)
    if not tbl:
        return []
    strings = T.split_table(d, tbl)
    return T.references(d, tbl, strings)


def main() -> None:
    tab = read_bgi(ARC)
    print("### gallery / setupforgallery titles")
    for name in ["setupforgallery", "gallery_02_04", "gallery_08_01", "gallery_10_07"]:
        ls = lines_of(tab, name)
        print(f"  -- {name} ({len(ls)} lines)")
        for s in ls[:40]:
            print("      ", s[:80])
    print()
    print("### ends of route families")
    for name in ["a180", "a190", "a300", "a310", "a410", "a480", "a490",
                 "b360", "c350", "e010", "e020", "e021", "e030", "e040", "9020"]:
        if name not in tab:
            continue
        ls = lines_of(tab, name)
        print(f"  -- {name}: {len(ls)} lines / {sum(map(len, ls))} chars")
        for s in ls[:2]:
            print("      first:", s[:78])
        for s in ls[-2:]:
            print("      last :", s[:78])
    print()
    print("### e020 vs e021 identical?")
    a, b = lines_of(tab, "e020"), lines_of(tab, "e021")
    print(f"  e020 {len(a)} lines {sum(map(len, a))} chars; e021 {len(b)} lines "
          f"{sum(map(len, b))} chars; equal={a == b}")
    print()
    print("### duplicate prose lines across scripts (top 12)")
    from collections import Counter
    cnt: Counter = Counter()
    where: dict[str, set] = {}
    for name in tab:
        d = D.decompress(tab[name])
        tbl = T.table_offset(d)
        if not tbl:
            continue
        strings = T.split_table(d, tbl)
        for s in T.references(d, tbl, strings):
            t = s.strip()
            if len(t) < 12:
                continue
            cnt[t] += 1
            where.setdefault(t, set()).add(name)
    for t, n in cnt.most_common(12):
        print(f"  x{n:2} {sorted(where[t])[:4]}  {t[:56]}")
    print()
    print("### main: inline string order with offsets")
    d = D.decompress(tab["main"])
    for m in ASCII_RUN.finditer(d):
        s = m.group().decode("ascii", "ignore")
        if re.fullmatch(r"[\w.]+", s):
            print(f"   0x{m.start():04x} {s}")


if __name__ == "__main__":
    main()
