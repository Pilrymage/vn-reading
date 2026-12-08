#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Narcissu 3rd: identify which script family is which story.

`narcissu 3rd -Die Dritte Welt-` is an omnibus of four chapters written by four
authors (VNDB v1542: 死神の花嫁 / メサイア / 小さなイリス / 白砂の高さへ).  The
script names are opaque (`nara03`, `nard07`, …), so this probe greps each family
for the words that only one of those stories can use, and prints the hits with
their neighbours.  Read-only; no book is written.
"""
from __future__ import annotations

import collections
import json
import re
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data" / "nitro_records"

# word -> why it discriminates
PROBES = {
    "伊丽丝": "小さなイリス のヒロイン",
    "辅祭": "教会（小さなイリス）",
    "姬子": "narcissu 2nd のヒロイン",
    "濑津美": "narcissu 1st のヒロイン",
    "死神": "死神の花嫁",
    "花嫁": "死神の花嫁",
    "结婚": "死神の花嫁",
    "救世主": "メサイア",
    "弥赛亚": "メサイア",
    " Messiah": "メサイア",
    "白砂": "白砂の高さへ",
    "卷云": "白砂の高さへ（雲の話）",
    "哥哥": "白砂の高さへ（兄）",
    "拓人": "narb の登場人物",
    "英治": "nara の登場人物",
    "海璃": "nara の登場人物",
    "7楼": "ホスピス（narcissu 共通）",
    "７楼": "ホスピス（narcissu 共通）",
}


def family(name: str) -> str:
    m = re.match(r"^([a-z]+[0-9]*)", name)
    return m.group(1) if m else name


def main() -> int:
    d = json.loads((DATA / "098-Narcissu.json").read_text(encoding="utf-8"))
    recs = d["records"]
    scenes: list[dict] = []
    cur = None
    for r in recs:
        if r["kind"] == "part":
            cur = {"name": r["text"], "lines": []}
            scenes.append(cur)
            continue
        if cur is not None and r.get("text"):
            cur["lines"].append(r["text"])
    fam_counts: dict[str, dict[str, int]] = collections.defaultdict(collections.Counter)
    for sc in scenes:
        fam = family(sc["name"])
        for ln in sc["lines"]:
            for w in PROBES:
                if w in ln:
                    fam_counts[fam][w] += 1
    print(f"{'family':8} " + " ".join(f"{w:>8}" for w in PROBES))
    for fam in sorted(fam_counts):
        row = fam_counts[fam]
        print(f"{fam:8} " + " ".join(f"{row.get(w, 0):>8}" for w in PROBES))
    print("\n--- context hits ---")
    for sc in scenes:
        fam = family(sc["name"])
        for i, ln in enumerate(sc["lines"]):
            for w in ("伊丽丝", "辅祭", "姬子", "濑津美", "死神", "花嫁", "救世主", "弥赛亚", "白砂", "卷云"):
                if w in ln:
                    print(f"  {fam:6} {sc['name']:9} [{i:4}] {w}: {ln[:64]}")
                    break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
