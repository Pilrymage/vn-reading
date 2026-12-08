#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Independent conservation check for the two -tree records.

Deliberately does not import the builders: it reads the published JSON files and
compares them against the untouched flat records, so a builder bug cannot hide
behind its own bookkeeping.

    python build_kirakira_check.py
"""
from __future__ import annotations

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
REC = DATA / "nitro_records"
TEXT = {"speech", "narration", "choice", "text"}
BOOKS = ["080-Kira Kira", "026-Hapymaher"]


def load(name: str) -> dict:
    return json.loads((REC / f"{name}.json").read_text(encoding="utf-8"))


def body(d: dict) -> list[dict]:
    return [r for r in d["records"] if r["kind"] in TEXT]


def part_table() -> None:
    """Per-part section/scene/char breakdown straight from the published trees."""
    for root in BOOKS:
        d = load(f"{root}-tree")
        print(f"== {root}")
        cur = None
        rows: list[list] = []
        for r in d["records"]:
            if r["kind"] == "part":
                cur = [r["text"], 0, 0, 0, 0]   # title, scenes, forks, recs, chars
                rows.append(cur)
            elif r["kind"] == "section":
                if cur is None:
                    continue
                if r["text"].startswith("▸"):
                    cur[2] += 1
                else:
                    cur[1] += 1
            elif r["kind"] in TEXT and cur is not None:
                cur[3] += 1
                cur[4] += len(r["text"])
        for t, sc, fk, n, c in rows:
            print(f"  {t[:46]:<46} 幕{sc:>4} 分歧{fk:>3} {n:>6} 段 {c:>8} 字")
        print(f"  合计 幕{sum(r[1] for r in rows)} 分歧{sum(r[2] for r in rows)} "
              f"{sum(r[3] for r in rows)} 段 {sum(r[4] for r in rows)} 字")


def scenes() -> None:
    """Per-scene records/chars inside the published trees (for the docs)."""
    for root in BOOKS:
        d = load(f"{root}-tree")
        print(f"== {root}")
        cur: list[list] = []
        title = ""
        for r in d["records"]:
            if r["kind"] == "part":
                for s in cur:
                    print(f"  {s[0][:46]:<46} {s[1]:>5} 段 {s[2]:>7} 字")
                cur = []
                title = r["text"]
                print(title)
            elif r["kind"] == "section":
                if r["text"].startswith("▸"):
                    print(f"    ▸ {r['text'][:64]}")
                else:
                    cur.append([r["text"], 0, 0])
            elif r["kind"] in TEXT and cur:
                cur[-1][1] += 1
                cur[-1][2] += len(r["text"])
        for s in cur:
            print(f"  {s[0][:46]:<46} {s[1]:>5} 段 {s[2]:>7} 字")


def main() -> int:
    if "--parts" in sys.argv:
        part_table()
        return 0
    if "--scenes" in sys.argv:
        scenes()
        return 0
    ok = True
    for root in BOOKS:
        old, new = load(root), load(f"{root}-tree")
        ob, nb = body(old), body(new)
        oc = sum(len(r["text"]) for r in ob)
        nc = sum(len(r["text"]) for r in nb)
        ms = (Counter((r["kind"], r["speaker"], r["text"]) for r in ob)
              == Counter((r["kind"], r["speaker"], r["text"]) for r in nb))
        # the concatenated text must be identical as a multiset of characters
        same_chars = Counter("".join(r["text"] for r in ob)) == \
            Counter("".join(r["text"] for r in nb))
        parts = sum(1 for r in new["records"] if r["kind"] == "part")
        secs = sum(1 for r in new["records"] if r["kind"] == "section")
        print(f"== {root}")
        print(f"   原 {len(ob):6} 段 / {oc:9} 字   新 {len(nb):6} 段 / {nc:9} 字   "
              f"差 {nc - oc:+d} 字")
        print(f"   记录多重集一致 {ms}   字符多重集一致 {same_chars}   "
              f"part {parts}  section {secs}")
        print(f"   原文 json sha1 {(hashlib.sha1((REC / f'{root}.json').read_bytes()).hexdigest()[:12])}"
              f"   tree sha1 {(hashlib.sha1((REC / f'{root}-tree.json').read_bytes()).hexdigest()[:12])}")
        if not ms or nc != oc or not same_chars:
            ok = False
        # spot-check: the first 3 body lines of the tree
        for r in nb[:3]:
            print(f"   ▸ {r['kind']:9} {r.get('speaker', ''):6} {r['text'][:56]}")
    print("ALL OK" if ok else "MISMATCH")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
