#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Classify `【…】` banner lines that an N2System script leaves in the body.

Nitro+ titles print the chapter name as a banner (`【File09:QUO VADIS】closed.`),
and `【DEAD END】` is the engine's failure caption, not prose. Left alone they
appear as ordinary paragraphs, so the reader hits a stray `closed.` mid-scene.

Only the unambiguous shapes are rewritten; a bracket that names an in-world
item (`【伊本·卡兹之粉的制法】`) stays exactly where it is, because it is text.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
RECORDS = DATA / "nitro_records"

# 【File09:QUO VADIS】closed.   /  【File10:BIG"C"】
CHAPTER = re.compile(r"^【(File\s*\d+[^】]*)】(?:closed\.)?\s*$", re.I)
# 【DEAD END】 and friends: the engine telling the player the route failed
DEADEND = re.compile(r"^【(?:DEAD\s*END|BAD\s*END|GAME\s*OVER)】\s*$", re.I)

sys.path.insert(0, str(Path(__file__).resolve().parent))
import emit  # noqa: E402


def classify(records: list[dict]) -> tuple[list[dict], int, int]:
    body: list[dict] = []
    chapters = deadends = 0
    for rec in records:
        text = (rec.get("text") or "").strip()
        if m := CHAPTER.match(text):
            chapters += 1
            body.append({"kind": "section", "speaker": "", "text": m.group(1).strip()})
            continue
        if DEADEND.match(text):
            deadends += 1
            body.append({"kind": "status", "speaker": "", "text": text})
            continue
        body.append(rec)
    return body, chapters, deadends


def main() -> int:
    names = sys.argv[1:] or [
        p.stem for p in RECORDS.glob("*.json")
        if json.loads(p.read_text(encoding="utf-8")).get("engine") in ("N2System (Nitro+)",)
        or "nitroplus" in str(json.loads(p.read_text(encoding="utf-8")).get("engine", ""))
    ]
    for name in names:
        p = RECORDS / f"{name}.json"
        if not p.exists():
            print(f"! {name}: 无记录")
            continue
        d = json.loads(p.read_text(encoding="utf-8"))
        recs, nchap, ndead = classify(d["records"])
        if not (nchap or ndead):
            print(f"- {name}: 无需处理")
            continue
        emit.write_book(
            root=d["root"],
            records=recs,
            file=d.get("file", ""),
            codec=d.get("codec", ""),
            engine=d.get("engine", ""),
            tag=d.get("tag"),
            note=(d.get("note", "") + f"；章节横幅 {nchap} 条转为小节、失败提示 {ndead} 条归附录").strip("；"),
        )
        print(f"  {name}: 章节 {nchap}，失败提示 {ndead}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
