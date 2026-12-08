#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Show a slice of the 024-Himawari record by chapter, with speakers.

    python build_himawari_show.py AK            # every AK chapter: head + tail
    python build_himawari_show.py AR_01 40      # 40 lines after AR_01
    python build_himawari_show.py --speakers CO # per-chapter speaker counts

Read-only.
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data" / "nitro_records"


def load() -> list[dict]:
    d = json.loads((DATA / "024-Himawari.json").read_text(encoding="utf-8"))
    return d["records"]


def main() -> int:
    args = sys.argv[1:]
    recs = load()
    if args and args[0] == "--speakers":
        want = args[1].upper()
        cur = ""
        for r in recs:
            if r["kind"] == "part":
                cur = r["text"]
            elif r["kind"] == "section":
                name = r["text"]
                acc = []
                i = recs.index(r) if False else None
        # second pass, simpler
        cur = ""
        i = 0
        while i < len(recs):
            r = recs[i]
            if r["kind"] == "part":
                cur = r["text"]
                i += 1
                continue
            if r["kind"] == "section" and r["text"].upper().startswith(want):
                j = i + 1
                spk = collections.Counter()
                chars = 0
                while j < len(recs) and recs[j]["kind"] not in ("part", "section"):
                    if recs[j]["speaker"]:
                        spk[recs[j]["speaker"]] += 1
                    chars += len(recs[j]["text"])
                    j += 1
                print(f"§ {r['text']:10s} recs={j-i-1:5d} chars={chars:6d} {spk.most_common(5)}")
                i = j
                continue
            i += 1
        return 0

    want = args[0].upper()
    n = int(args[1]) if len(args) > 1 else 8
    i = 0
    hits = 0
    while i < len(recs):
        r = recs[i]
        if r["kind"] == "section" and r["text"].upper().startswith(want):
            j = i + 1
            while j < len(recs) and recs[j]["kind"] not in ("part", "section"):
                j += 1
            hits += 1
            print(f"--- § {r['text']}  ({j - i - 1} recs)")
            for k in range(i + 1, min(j, i + 1 + n)):
                print(f"   {recs[k]['kind'][:4]:4s} <{recs[k]['speaker'][:8]:8s}> {recs[k]['text'][:88]}")
            if j - i - 1 > n:
                print("   ...")
                for k in range(max(i + 1 + n, j - 4), j):
                    print(f"   {recs[k]['kind'][:4]:4s} <{recs[k]['speaker'][:8]:8s}> {recs[k]['text'][:88]}")
            i = j
            continue
        i += 1
    print(f"# {hits} chapters matched")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
