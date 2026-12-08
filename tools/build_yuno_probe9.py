#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""YU-NO: find every epilogue / ending block by its formulaic first line.

YU-NO's happy endings all open with the same phrase (「あれから数年‥‥」) and the
bad ends all open with the same awakening scene, so the endings can be located
without reading 1.58M chars.
"""
from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_ai5 import Ai5Arc  # noqa: E402
from extract_yuno import text_runs, clean, SPEAKER_HEAD  # noqa: E402

BASE = Path(r"F:\Galgame\_extract\014-YU-NO\YU-NO")
PATTERNS = {
    "epilogue": re.compile(r"^あれから数年"),
    "ending_roll": re.compile(r"エンディング|スタッフ|おしまい|終わり"),
    "badend_open": re.compile(r"^（んん‥‥‥‥。）$"),
}


def main() -> int:
    arc = Ai5Arc(BASE / "vMES.ARC")
    for tag, pat in PATTERNS.items():
        print(f"\n### {tag}")
        for e in arc.entries:
            runs = [clean(s) for _, s in text_runs(arc.read(e))]
            runs = [r for r in runs if r]
            hit = next((i for i, r in enumerate(runs) if pat.search(r)), None)
            if hit is None:
                continue
            spk: Counter = Counter()
            for r in runs:
                m = SPEAKER_HEAD.match(r)
                if m:
                    spk[clean(m.group(1))] += 1
            n = sum(spk.values()) or 1
            top = " ".join(f"{k}={v * 100 // n}%" for k, v in spk.most_common(4))
            print(f"  {e['name']:<15} runs={len(runs):>4} pos={hit:>3}  {top}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
