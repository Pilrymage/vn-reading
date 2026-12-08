#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Dump the readable text of chosen YU-NO scripts, to learn what each family is."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_ai5 import Ai5Arc  # noqa: E402
from extract_yuno import text_runs, clean  # noqa: E402

BASE = Path(r"F:\Galgame\_extract\014-YU-NO\YU-NO")


def show(arc: Ai5Arc, name: str, limit: int = 40) -> None:
    e = next((x for x in arc.entries if x["name"] == name), None)
    if e is None:
        print(f"!! {name} missing")
        return
    raw = arc.read(e)
    runs = [clean(s) for _, s in text_runs(raw)]
    runs = [r for r in runs if r]
    print(f"\n=== {name}  {len(raw)}B  {len(runs)} runs")
    for r in runs[:limit]:
        print("   ", r[:110])
    if len(runs) > limit:
        print(f"    … (+{len(runs) - limit})")


def main(argv: list[str]) -> int:
    arc = Ai5Arc(BASE / "vMES.ARC")
    names = argv or ["01I.MES", "A02.MES", "B09I.MES", "C_END.MES", "D_A17.MES",
                     "E01.MES", "F01.MES", "P01.MES", "Z00.MES", "WARP.MES",
                     "CROSS.MES", "CROG.MES", "END.MES", "SP50.MES", "OMA05.MES", "MAP0.MES"]
    for nm in names:
        show(arc, nm)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
