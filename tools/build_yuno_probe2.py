#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Look for inter-script jump targets inside YU-NO .MES bytecode.

Hypothesis: AI5WIN stores the "next scene" file name as an ASCII NUL-terminated
string inside the script that jumps to it. If true the whole control-flow graph
can be read straight out of the bytecode instead of guessed.
"""
from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_ai5 import Ai5Arc  # noqa: E402

BASE = Path(r"F:\Galgame\_extract\014-YU-NO\YU-NO")
ASCII_RUN = re.compile(rb"[\x20-\x7e]{3,}")
MESNAME = re.compile(rb"[0-9A-Z][0-9A-Za-z_]{1,12}\.MES")


def main() -> int:
    arc = Ai5Arc(BASE / "vMES.ARC")
    names = {e["name"] for e in arc.entries}
    hits = 0
    per = {}
    for e in arc.entries:
        raw = arc.read(e)
        found = [m.group(0).decode("ascii") for m in MESNAME.finditer(raw)]
        found = [f for f in found if f in names]
        if found:
            per[e["name"]] = found
            hits += 1
    print(f"scripts with .MES-name references: {hits}/{arc.count}")
    for k in list(per)[:12]:
        print(f"  {k:<14} -> {per[k]}")
    # what do the ASCII runs look like in general?
    e = next(x for x in arc.entries if x["name"] == "01.MES")
    raw = arc.read(e)
    print(f"\n01.MES: {len(raw)} bytes")
    print(raw[:160].hex(" "))
    print("ascii runs:", [m.group(0)[:40] for m in ASCII_RUN.finditer(raw)][:20])
    # header of a route-ish script
    for nm in ("A02.MES", "Z00.MES", "CROS.MES"):
        e = next((x for x in arc.entries if x["name"] == nm), None)
        if not e:
            continue
        raw = arc.read(e)
        print(f"\n{nm}: {len(raw)} bytes; head={raw[:64].hex(' ')}")
        print("  ascii:", [m.group(0)[:60] for m in ASCII_RUN.finditer(raw)][:12])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
