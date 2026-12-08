#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe 033 Ciconia: how `pscript.dat` is chunked (chapters? menus?).

Read-only. NScripter/PONScripter source is line-oriented: `*label`, `selnum`,
`if`, `goto`, `jump`, `chapter`... so the file itself carries the structure
that the flat record lost.
"""
from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

SRC = Path(r"F:\Galgame\_extract\033-Ciconia\Ciconia When They Cry Phase 1\pscript.dat")
XOR = 0x84


def lines() -> list[str]:
    data = bytes(b ^ XOR for b in SRC.read_bytes())
    return data.decode("utf-8", "replace").splitlines()


def main() -> int:
    ls = lines()
    print(f"lines={len(ls)}")
    first = Counter()
    for l in ls:
        s = l.strip()
        if not s:
            continue
        head = s.split()[0]
        first[head] += 1
    print("\n--- command head frequency (top 60) ---")
    for k, v in first.most_common(60):
        print(f"{v:>6} {k}")

    print("\n--- chapter titles / menu title strings ---")
    pat = re.compile(r"(第[0-9一二三四五六七八九十]+[章話幕]|CHAPTER|Chapter|EPISODE|Episode|EP\.?\s*[0-9]|章節|エピソード)")
    for i, l in enumerate(ls):
        if pat.search(l):
            print(f"{i:>7} {l[:120]}")

    print("\n--- select / selnum blocks ---")
    for i, l in enumerate(ls):
        s = l.strip()
        if s.startswith("selnum") or s.startswith("select") or s.startswith("*") and "select" in s.lower():
            print(f"{i:>7} {s[:120]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
