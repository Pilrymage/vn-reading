#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe YU-NO (AI5WIN) archives: entry names, sizes, raw bytecode shape.

Read-only. Writes nothing except stdout (and optional JSON via --json).
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_ai5 import Ai5Arc  # noqa: E402

BASE = Path(r"F:\Galgame\_extract\014-YU-NO\YU-NO")


def dump_arc(name: str) -> Ai5Arc:
    arc = Ai5Arc(BASE / name)
    print(f"== {name}: {arc.count} entries, keys={tuple(hex(k) for k in arc.keys)}")
    return arc


def main() -> int:
    for nm in ("vMES.ARC", "MES.ARC"):
        arc = dump_arc(nm)
        names = [e["name"] for e in arc.entries]
        print("  first 20:", names[:20])
        print("  last 20:", names[-20:])
        stems = [n.rsplit(".", 1)[0] for n in names]
        pref = Counter(re.split(r"[_\-]", s, maxsplit=1)[0] for s in stems)
        print(f"  distinct stems: {len(set(stems))}, distinct prefixes: {len(pref)}")
        print("  prefixes:", " ".join(sorted(pref)))
        sizes = [len(arc.read(e)) for e in arc.entries]
        print(f"  decoded total: {sum(sizes)} bytes; min={min(sizes)} max={max(sizes)}")
        empty = [e["name"] for e, s in zip(arc.entries, sizes) if s == 0]
        print(f"  zero-len entries: {len(empty)} {empty[:10]}")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
