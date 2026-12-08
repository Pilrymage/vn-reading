#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""YU-NO: final numbers to quote in 剧情结构_YUNO.md (evidence, read-only)."""
from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_ai5 import Ai5Arc  # noqa: E402
from extract_yuno import text_runs, clean, SPEAKER_HEAD  # noqa: E402

BASE = Path(r"F:\Galgame\_extract\014-YU-NO\YU-NO")


def body_and_spk(arc, entry):
    runs = [clean(s) for _, s in text_runs(arc.read(entry))]
    runs = [r for r in runs if r]
    spk = Counter()
    for r in runs:
        m = SPEAKER_HEAD.match(r)
        if m:
            spk[clean(m.group(1))] += 1
    return "\n".join(runs), spk, sum(len(r) for r in runs)


def main() -> int:
    arc = Ai5Arc(BASE / "vMES.ARC")
    names = [e["name"] for e in arc.entries]
    text = {}
    for e in arc.entries:
        text[e["name"]] = body_and_spk(arc, e)
    E = [n for n in names if re.match(r"^E\d", n)]
    F = [n for n in names if re.match(r"^F\d", n)]
    fbody = {n: text[n][0] for n in F}
    shared = [n for n in E if text[n][0] in fbody.values()]
    print(f"E scripts {len(E)}, F scripts {len(F)}, E with an F twin {len(shared)}")
    shared_chars = sum(text[n][2] for n in shared)
    print(f"  shared text chars (one side): {shared_chars}")
    fbody_set = set(fbody.values())
    eonly = [n for n in E if text[n][0] not in fbody_set]
    ebody = {n: text[n][0] for n in E}
    fonly = [n for n in F if text[n][0] not in ebody.values()]
    print(f"  E-only {len(eonly)}, F-only {len(fonly)}")
    for tag, lst in (("E-only", eonly), ("F-only", fonly)):
        tot = sum(text[n][2] for n in lst)
        agg = Counter()
        for n in lst:
            agg.update(text[n][1])
        s = sum(agg.values()) or 1
        print(f"  {tag} {tot} chars :: " + " ".join(f"{k}={v*100//s}%" for k, v in agg.most_common(6)))
    print("\nF-only scripts:")
    for n in sorted(fonly, key=lambda x: -text[x][2]):
        agg = text[n][1]
        s = sum(agg.values()) or 1
        top = " ".join(f"{k}={v*100//s}%" for k, v in agg.most_common(2))
        print(f"  {n:<14}{text[n][2]:>6}  {top}")
    print("\nE-only scripts (top 8):")
    for n in sorted(eonly, key=lambda x: -text[x][2])[:8]:
        agg = text[n][1]
        s = sum(agg.values()) or 1
        top = " ".join(f"{k}={v*100//s}%" for k, v in agg.most_common(2))
        print(f"  {n:<14}{text[n][2]:>6}  {top}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
