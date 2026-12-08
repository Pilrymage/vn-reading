#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""YU-NO: first narrative line of every base (room) script, to name locations."""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_ai5 import Ai5Arc  # noqa: E402
from extract_yuno import text_runs, clean  # noqa: E402

BASE = Path(r"F:\Galgame\_extract\014-YU-NO\YU-NO")
BASE_SCRIPT = re.compile(r"^(\d+|[A-Z]+|D_[ABC]\d+|\d+[A-Z]?[0-9]*[A-Z]?)$")


def main() -> int:
    arc = Ai5Arc(BASE / "vMES.ARC")
    rows = []
    for e in arc.entries:
        stem = e["name"].rsplit(".", 1)[0]
        if not re.fullmatch(r"\d{1,2}|[A-Z]\d{1,2}|D_[ABC]\d{2}|Z\d{2}[A-G]?", stem):
            continue
        runs = [clean(s) for _, s in text_runs(arc.read(e))]
        runs = [r for r in runs if r]
        first = runs[0] if runs else ""
        rows.append((stem, len(runs), first[:46]))
    for stem, n, first in sorted(rows, key=lambda r: (r[0][0].isdigit() is False, r[0])):
        print(f"{stem:<9} n={n:<4} {first}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
