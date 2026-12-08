#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""ONE：把指定场景的正文开头/结尾/说话人打出来（只读，判剧情用）。"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from collections import Counter

sys.stdout.reconfigure(encoding="utf-8")
DATA = Path(__file__).resolve().parent.parent / "data"
ROOT = "096-One To the Radiant Season"


def load() -> dict[int, dict]:
    d = json.loads((DATA / "nitro_records" / f"{ROOT}.json").read_text(encoding="utf-8"))
    out: dict[int, dict] = {}
    cur = None
    for r in d["records"]:
        if r["kind"] == "part":
            continue
        if r["kind"] == "section":
            m = re.search(r"SEEN(\d{4})", r["text"])
            cur = {"num": int(m.group(1)) if m else -1, "rows": [], "label": r["text"]}
            if cur["num"] >= 0:
                out[cur["num"]] = cur
            continue
        if cur is not None:
            cur["rows"].append(r)
    return out


def main() -> int:
    scenes = load()
    want = [int(x) for x in sys.argv[1:]] or sorted(scenes)
    for n in want:
        s = scenes.get(n)
        if not s:
            print(f"--- SEEN{n:04d} 缺失")
            continue
        rows = s["rows"]
        sp = Counter(r["speaker"] for r in rows if r["speaker"])
        print(f"\n=== SEEN{n:04d} {s['label']}  {len(rows)} 段  spk={dict(sp.most_common(5))}")
        for r in rows[:6]:
            print(f"  > {r['kind'][:4]} {r['speaker']}: {r['text'][:70]}")
        print("  ...")
        for r in rows[-4:]:
            print(f"  < {r['kind'][:4]} {r['speaker']}: {r['text'][:70]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
