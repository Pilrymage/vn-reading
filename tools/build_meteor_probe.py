#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe 035 Meteor World Actor: what structure the embedded `.ast` blocks carry.

Read-only. Prints one line per block: order index, lang prefix, savetitle,
entry count, first/last text, so the route tree can be judged from evidence.
"""
from __future__ import annotations

import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import extract_advhd as A  # noqa: E402

EXE = A.EXTRACT / "035-Meteor World Actor/流星·世界演绎者/流星·世界演绎者V1.01.exe"


def main() -> int:
    data = EXE.read_bytes()
    starts = [m.start() for m in re.finditer(rb"ast = \{\r\n", data)]
    print(f"blocks={len(starts)}")
    rows = []
    for k, p in enumerate(starts):
        i = p + len(b"ast = {\r\n")
        depth = 1
        while i < len(data) and depth:
            c = data[i:i + 1]
            if c == b"{":
                depth += 1
            elif c == b"}":
                depth -= 1
            i += 1
        chunk = data[p:i].decode("utf-8", "replace")
        recs = A.parse_ast(chunk)
        langs = re.findall(r'lang="([0-9]+)_([0-9]+)"', chunk)
        pref = Counter(a for a, b in langs)
        title = re.search(r'\{"savetitle",text="([^"]*)"\}', chunk)
        rows.append(
            {
                "k": k,
                "langs": sorted(pref),
                "n": len(recs),
                "title": title.group(1) if title else "",
                "first": recs[0]["text"][:40] if recs else "",
                "last": recs[-1]["text"][:40] if recs else "",
                "first2": (recs[1]["text"][:30] if len(recs) > 1 else ""),
            }
        )
    for r in rows:
        print(
            f'{r["k"]:>3} {r["langs"]} n={r["n"]:>4} [{r["title"]}] '
            f'| {r["first"]} || {r["last"]}'
        )
    print("\n--- prefixes across blocks ---")
    for p in sorted({x for r in rows for x in r["langs"]}):
        ks = [r["k"] for r in rows if p in r["langs"]]
        print(p, "blocks:", ks)
    print("\n--- titles ---")
    for r in rows:
        print(f'{r["k"]:>3} {r["langs"]} {r["title"]}')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
