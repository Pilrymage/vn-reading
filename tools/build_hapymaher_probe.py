#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Read-only probe: 026-Hapymaher scene inventory (files on disk + record blocks)."""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

DATA = Path(__file__).resolve().parent.parent / "data"
REC = DATA / "nitro_records" / "026-Hapymaher.json"
SC = Path(r"F:\Galgame\_extract\026-Hapymaher\ハピメア\mai\sc")
TEXT = {"speech", "narration", "choice", "text"}

HERO = ["有栖", "咲", "弥生", "景子", "舞亜", "メア", "透", "夜々"]


def blocks() -> None:
    """Split the flat record at filename sections; report each block."""
    d = json.loads(REC.read_text(encoding="utf-8"))
    recs = d["records"]
    out = []
    cur = None
    part = ""
    for r in recs:
        if r["kind"] == "part":
            part = r["text"]
            continue
        if r["kind"] == "section":
            t = r["text"]
            if re.fullmatch(r"[a-z]+\d+[a-z0-9]*", t):
                cur = {"name": t, "part": part, "recs": [], "secs": []}
                out.append(cur)
            elif cur is not None:
                cur["secs"].append(t)
            continue
        if cur is not None:
            cur["recs"].append(r)
        else:
            out.append({"name": "(head)", "part": part, "recs": [r], "secs": []})
    print(f"{len(out)} blocks")
    for b in out:
        txt = [r for r in b["recs"] if r["kind"] in TEXT]
        chars = sum(len(r["text"]) for r in txt)
        print(f"  {b['name']:12} {len(txt):5} 段 {chars:7} 字  secs={b['secs'][:3]}"
              f" | {txt[0]['text'][:28] if txt else ''}")
        print(f"      last: {txt[-1]['text'][:60] if txt else ''}")


def census() -> None:
    d = json.loads(REC.read_text(encoding="utf-8"))
    recs = d["records"]
    fam: dict[str, Counter] = {}
    cur = "?"
    for r in recs:
        if r["kind"] == "section" and re.fullmatch(r"[a-z]+\d+[a-z0-9]*", r["text"]):
            cur = re.match(r"[a-z]+", r["text"]).group(0)
        elif r["kind"] in TEXT:
            c = fam.setdefault(cur, Counter())
            for h in HERO:
                if h in r["text"]:
                    c[h] += 1
    for f in sorted(fam):
        print(f"  {f:8} {dict(fam[f].most_common(8))}")


def speakers() -> None:
    d = json.loads(REC.read_text(encoding="utf-8"))
    recs = d["records"]
    fam: dict[str, Counter] = {}
    cur = "?"
    for r in recs:
        if r["kind"] == "section" and re.fullmatch(r"[a-z]+\d+[a-z0-9]*", r["text"]):
            cur = re.match(r"[a-z]+", r["text"]).group(0)
        elif r["kind"] == "speech" and r.get("speaker"):
            fam.setdefault(cur, Counter())[r["speaker"]] += 1
    for f in sorted(fam):
        print(f"  {f:8} {dict(fam[f].most_common(10))}")


def files() -> None:
    names = sorted(p.stem for p in SC.glob("*.ps3"))
    for n in names:
        print(" ", n)


def chapters() -> None:
    """Per-chapter totals inside the 共通線, split on the in-file 第Ｎ話 headings."""
    d = json.loads((REC.parent / "026-Hapymaher-tree.json").read_text(encoding="utf-8"))
    cur_part = cur_ch = "-"
    agg: dict[str, list] = {}
    order: list[str] = []
    for r in d["records"]:
        if r["kind"] == "part":
            cur_part = r["text"].split("　")[0]
        elif r["kind"] == "section":
            t = r["text"]
            if re.match(r"第[１-９]話", t):
                cur_ch = t

        elif r["kind"] in TEXT:
            k = f"{cur_part} | {cur_ch}"
            if k not in agg:
                agg[k] = [0, 0]
                order.append(k)
            agg[k][0] += 1
            agg[k][1] += len(r["text"])
    for k in order:
        n, c = agg[k]
        print(f"  {n:6} 段 {c:7} 字   {k}")


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "blocks"
    {"blocks": blocks, "census": census, "speakers": speakers, "files": files,
     "chapters": chapters}[what]()
