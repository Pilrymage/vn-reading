#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""YU-NO: per-script speaker profile, for route attribution."""
from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_ai5 import Ai5Arc  # noqa: E402
from extract_yuno import text_runs, clean, SPEAKER_HEAD  # noqa: E402

BASE = Path(r"F:\Galgame\_extract\014-YU-NO\YU-NO")
HEROINES = ("亜由美", "澪", "美月", "香織", "神奈", "ユーノ", "結城", "絵里子", "龍蔵寺")


def fam(name: str) -> str:
    stem = name.rsplit(".", 1)[0]
    m = re.match(r"^(D_[ABC]|[A-Z]+)", stem)
    if re.match(r"^\d", stem):
        return "NUM"
    if stem.startswith("D_"):
        return "D_" + stem[2]
    return m.group(1) if m else "?"


def main() -> int:
    want = set(sys.argv[1:]) or {"C", "D", "D_A", "D_B", "D_C", "E", "F", "Z", "NUM"}
    arc = Ai5Arc(BASE / "vMES.ARC")
    rows = []
    for e in arc.entries:
        f = fam(e["name"])
        if f not in want:
            continue
        runs = [clean(s) for _, s in text_runs(arc.read(e))]
        runs = [r for r in runs if r]
        chars = sum(len(r) for r in runs)
        spk: Counter = Counter()
        for r in runs:
            m = SPEAKER_HEAD.match(r)
            if m:
                spk[clean(m.group(1))] += 1
        rows.append((f, e["name"], chars, spk))
    for f in sorted(want):
        sub = [r for r in rows if r[0] == f]
        tot = sum(r[2] for r in sub)
        print(f"\n### {f}: {len(sub)} scripts, {tot} chars")
        for f2, nm, ch, spk in sorted(sub, key=lambda r: -r[2]):
            n = sum(spk.values()) or 1
            top = " ".join(f"{k}={v * 100 // n}%" for k, v in spk.most_common(3))
            if ch >= 1500:
                print(f"  {nm:<14}{ch:>7}  {top}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
