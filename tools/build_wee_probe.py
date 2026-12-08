#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe the four NA targets: WEE 1/2/3 and Narcissu.

Read-only. Prints top-level keys, record kind histogram, first/last lines and
any engine-looking markers in the text so a structure decision can be made from
evidence rather than from filenames alone.
"""
from __future__ import annotations

import collections
import json
import re
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data" / "nitro_records"

TARGETS = [
    "45001-WEE1",
    "45002-WORLD END ECONOMiCA EP.02",
    "45003-WORLD END ECONOMiCA EP.03",
    "098-Narcissu",
    "98001-narcissu",
]


def short(s: str, n: int = 40) -> str:
    s = (s or "").replace("\n", "\\n")
    return s[:n]


def probe(root: str) -> None:
    p = DATA / f"{root}.json"
    if not p.exists():
        print(f"!! missing {p}")
        return
    d = json.loads(p.read_text(encoding="utf-8"))
    recs = d.get("records", [])
    print("=" * 100)
    print(f"### {root}   ({p.stat().st_size/1e6:.2f} MB)")
    print(f"keys      : {sorted(d.keys())}")
    for k in ("file", "codec", "engine", "tag", "note"):
        print(f"{k:10}: {short(str(d.get(k)), 160)}")
    print(f"stats     : {d.get('stats')}")
    print(f"status    : {len(d.get('status') or [])} 条")
    kinds = collections.Counter(r.get("kind") for r in recs)
    print(f"records   : {len(recs)}   kinds={dict(kinds)}")
    spk = collections.Counter(r.get("speaker") for r in recs if r.get("speaker"))
    print(f"speakers  : {len(spk)}  top={spk.most_common(12)}")
    print("--- head 20 ---")
    for i, r in enumerate(recs[:20]):
        print(f"  [{i:6}] {r.get('kind','')[:8]:8} {short(r.get('speaker')):12} | {short(r.get('text'), 60)}")
    print("--- tail 10 ---")
    for i, r in enumerate(recs[-10:], start=len(recs) - 10):
        print(f"  [{i:6}] {r.get('kind','')[:8]:8} {short(r.get('speaker')):12} | {short(r.get('text'), 60)}")


def scan_markers(root: str) -> None:
    """Count in-text markers that could carry scene boundaries."""
    p = DATA / f"{root}.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    recs = d.get("records", [])
    pats = {
        "sc\\d+": re.compile(r"\bsc\d{2,3}", re.I),
        "chapter/章": re.compile(r"^第[0-9一二三四五六七八九十百]+[章話話幕節]"),
        "EP/エピ": re.compile(r"(?:EP\.?\s*\d|エピソード|Episode)", re.I),
        "star-label": re.compile(r"^\*[A-Za-z_]"),
        "bracket-tag": re.compile(r"^\[[^\]]{1,12}\]$"),
        "star-comment": re.compile(r"^;//"),
        "@macro": re.compile(r"^@{1,2}[a-z]"),
    }
    print("=" * 100)
    print(f"### markers in {root}")
    for name, rx in pats.items():
        hits = [i for i, r in enumerate(recs) if rx.search(r.get("text") or "")]
        print(f"  {name:14} {len(hits):6}  first={hits[:6]}")
    # 13-char-ish all-caps lines often mark chapter cards
    print("--- lines that are short & bracketed/full-width ---")
    n = 0
    for i, r in enumerate(recs):
        t = (r.get("text") or "").strip()
        if 0 < len(t) <= 24 and re.match(r"^[【\[（(〔].*[】\]）)〕]$", t):
            print(f"  [{i:6}] {t}")
            n += 1
            if n >= 30:
                break


if __name__ == "__main__":
    which = sys.argv[1:] or TARGETS
    for w in which:
        probe(w)
    for w in which:
        scan_markers(w)
