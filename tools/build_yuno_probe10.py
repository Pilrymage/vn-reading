#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""YU-NO: which scripts contain a given phrase (evidence finder)."""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_ai5 import Ai5Arc  # noqa: E402
from extract_yuno import text_runs, clean, SPEAKER_HEAD  # noqa: E402

BASE = Path(r"F:\Galgame\_extract\014-YU-NO\YU-NO")


def main(argv: list[str]) -> int:
    arc = Ai5Arc(BASE / "vMES.ARC")
    hits: dict[str, list[str]] = {p: [] for p in argv}
    for e in arc.entries:
        runs = [clean(s) for _, s in text_runs(arc.read(e))]
        body = "\n".join(r for r in runs if r)
        for p in argv:
            if p in body:
                hits[p].append(e["name"])
    for p, names in hits.items():
        print(f"\n{p!r}: {len(names)} scripts")
        print("  " + " ".join(sorted(names)[:60]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
