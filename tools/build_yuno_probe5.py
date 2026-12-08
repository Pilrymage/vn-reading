#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""YU-NO: every distinct ASCII string in the bytecode that is not an asset name.

Looking for flag names, world labels, or any leftover identifier that tells us
how the game itself names its parallel worlds.
"""
from __future__ import annotations

import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_ai5 import Ai5Arc  # noqa: E402

BASE = Path(r"F:\Galgame\_extract\014-YU-NO\YU-NO")
ASCII_RUN = re.compile(rb"[\x20-\x7e]{2,}")
ASSET = re.compile(r"\.(gp8|gp4|wav|mes|bmp|txt|dat|gpx|gp9|cdt)$", re.I)


def main() -> int:
    arc = Ai5Arc(BASE / "vMES.ARC")
    cnt: Counter = Counter()
    where: dict[str, set] = defaultdict(set)
    for e in arc.entries:
        raw = arc.read(e)
        for m in ASCII_RUN.finditer(raw):
            s = m.group(0).decode("ascii")
            if ASSET.search(s):
                continue
            cnt[s] += 1
            if len(where[s]) < 4:
                where[s].add(e["name"])
    print(f"distinct non-asset strings: {len(cnt)}")
    for s, c in cnt.most_common(200):
        print(f"{c:>5}  {s!r:<40} {sorted(where[s])[:3]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
