#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Quality check + structure hunt for 103-Newton.

1. show 10 random Chinese messages next to their Japanese twin (alignment proof);
2. type histogram of the CatScene string records, to see whether 0xF0 (script
   name) / 0xF1 (line) carry real scene names we can use as chapter titles.
"""
from __future__ import annotations

import collections
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_cs2_newton as E  # noqa: E402
from extract_newton import cstl_header, walk_records, clean  # noqa: E402


def main() -> None:
    p = E.GAME / "scene.int"
    _raw, ents = E.read_kif(p)
    dec, filekey, _s = E.decrypt_table(p, ents)
    scenes, cstls = [], []
    with p.open("rb") as fh:
        for e in dec[1:]:
            if not e["ok"]:
                continue
            fh.seek(e["off"])
            b = E.decrypt_data(fh.read(e["len"]), filekey)
            (cstls if b[:4] == b"CSTL" else scenes).append((e, b))

    # 1. alignment proof
    e, b = cstls[3]
    pos, tags = cstl_header(b)
    recs, _end, exact = walk_records(b, pos + 1)
    print(f"blob#{e['i']} exact={exact} recs={len(recs)}")
    msg = [recs[i:i + 4] for i in range(0, len(recs) - 3, 4)]
    random.seed(7)
    for grp in random.sample(msg, min(10, len(msg))):
        n_cn, cn, n_jp, jp = [x.decode("utf-8", "replace") for x in grp]
        print(f"   [cn] {clean(n_cn)}|{clean(cn)[:48]}")
        print(f"   [jp] {clean(n_jp)}|{clean(jp)[:48]}")

    # 2. CatScene record types
    types = collections.Counter()
    names = collections.Counter()
    for e, b in scenes:
        body = E.split_cst(b)
        if not body:
            continue
        for t, c in E.parse_cst(body):
            types[t] += 1
            if t == 0xF0:
                names[c.decode("cp932", "replace")] += 1
    print("\nCatScene record types:", {hex(k): v for k, v in types.most_common(10)})
    print("0xF0 distinct:", len(names), list(names)[:20])
    print(f"scenes with a 0xF0 name: {sum(1 for e,b in scenes if b[:8]==b'CatScene')} candidates")
    # what do the first 6 scenes look like?
    for e, b in scenes[:6]:
        body = E.split_cst(b)
        lines = E.parse_cst(body) if body else []
        print(f"\n scene#{e['i']} len={len(b)} strings={len(lines)}")
        for t, c in lines[:12]:
            print(f"   {t:#04x} {c.decode('cp932', 'replace')[:52]!r}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
