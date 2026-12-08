#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""ONE 场景一览（只读）：把 struct_one.json 打成人类可读的表。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
DATA = Path(__file__).resolve().parent.parent / "data"
d = json.loads((DATA / "engine_trials" / "struct_one.json").read_text(encoding="utf-8"))
rec = {x["num"] for x in d["record_scenes"]}
lim = int(sys.argv[1]) if len(sys.argv) > 1 else 0
for s in d["scenes"]:
    if s["chars"] < lim:
        continue
    sp = ",".join(s["speakers"][:5])
    head = (s["head"][0] if s["head"] else "")[:40]
    tag = "R" if s["num"] in rec else "-"
    print(f"{s['num']:>5} {tag} {s['date']:>7} {s['n_lines']:>4} {s['chars']:>6} [{sp}] {head}")
