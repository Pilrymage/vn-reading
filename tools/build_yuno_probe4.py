#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""YU-NO: speaker histogram per script family, to identify what each family is."""
from __future__ import annotations

import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_ai5 import Ai5Arc  # noqa: E402
from extract_yuno import text_runs, clean, SPEAKER_HEAD, SPEAKER_TAIL  # noqa: E402

BASE = Path(r"F:\Galgame\_extract\014-YU-NO\YU-NO")


def family(name: str) -> str:
    stem = name.rsplit(".", 1)[0]
    if re.match(r"^\d", stem):
        return "NUM"
    if stem.startswith("D_A"):
        return "D_A"
    if stem.startswith("D_B"):
        return "D_B"
    if stem.startswith("D_C"):
        return "D_C"
    m = re.match(r"^([A-Z]+)", stem)
    return m.group(1) if m else "?"


def main() -> int:
    arc = Ai5Arc(BASE / "vMES.ARC")
    fam_speakers: dict[str, Counter] = defaultdict(Counter)
    fam_chars: dict[str, int] = Counter()
    fam_scripts: dict[str, int] = Counter()
    all_spk: Counter = Counter()
    for e in arc.entries:
        raw = arc.read(e)
        runs = [clean(s) for _, s in text_runs(raw)]
        runs = [r for r in runs if r]
        fam = family(e["name"])
        fam_scripts[fam] += 1
        for r in runs:
            m = SPEAKER_HEAD.match(r)
            if m:
                sp = clean(m.group(1))
                fam_speakers[fam][sp] += 1
                all_spk[sp] += 1
                fam_chars[fam] += len(m.group(2))
            else:
                fam_chars[fam] += len(r)
    print("all speakers:", len(all_spk))
    print(", ".join(f"{k}:{v}" for k, v in all_spk.most_common()))
    print()
    for fam in sorted(fam_scripts, key=lambda f: -fam_chars[f]):
        tot = sum(fam_speakers[fam].values()) or 1
        top = fam_speakers[fam].most_common(6)
        print(f"{fam:<5} scripts={fam_scripts[fam]:>3} chars={fam_chars[fam]:>7} "
              f"speech={sum(fam_speakers[fam].values()):>6} :: "
              + "  ".join(f"{k}={v * 100 // tot}%" for k, v in top))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
