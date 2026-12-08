#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""076-Pygmalion of Overlapping Shadows (propeller / StarForce): MPK probe.

  1. per-file head/tail hexdump
  2. entropy + ascii-run census (are names/scripts stored in clear?)
  3. try to read the head as a plausible index table under several layouts
  4. locate the biggest plain-text block if any
"""
from __future__ import annotations

import math
import re
import struct
import sys
from collections import Counter
from pathlib import Path

GAME = Path(r"F:\Galgame\_extract\076-Pygmalion of Overlapping Shadows\愿望的碎片与白银契约者")
OUT = Path(r"D:\github\vn-reading\tools\_pyg_probe.txt")

TARGETS = ["Scenario.mpk", "System.mpk", "cm.mpk", "bga2.mpk", "sam.mpk", "cf.mpk",
           "a.mpk", "v.mpk", "s.mpk", "g.mpk", "m.mpk", "obj.mpk", "sa.mpk"]


def entropy(b: bytes) -> float:
    c = Counter(b)
    n = len(b)
    return -sum(v / n * math.log2(v / n) for v in c.values())


def main() -> None:
    lines: list[str] = []
    say = lines.append

    for name in TARGETS:
        p = GAME / name
        if not p.exists():
            continue
        raw = p.read_bytes()
        head = raw[:0x100]
        tail = raw[-0x100:]
        say(f"\n== {name}  size={len(raw)}")
        say(f"   entropy={entropy(raw[:262144]):.3f} zero={raw.count(0)/len(raw):.4f}")
        for ln in (6, 10):
            runs = [m.group() for m in re.finditer(rb"[\x20-\x7e]{%d,}" % ln, raw)]
            say(f"   ascii>={ln}: n={len(runs)} sample={runs[:4]}")
        say(f"   head: {head.hex(' ')}")
        say(f"   tail: {tail.hex(' ')}")
        u32 = struct.unpack_from("<32I", raw, 0)
        say(f"   u32[0:32] LE: {u32}")
        # hypothesis: u32 count at 4, table right after
        cnt = struct.unpack_from("<I", raw, 4)[0]
        say(f"   count@4={cnt}  (size-8)/cnt={(len(raw)-8)/max(cnt,1):.2f}")

    # who has the largest plain-ascii density?
    say("\n--- ascii density census (all mpk) ---")
    rows = []
    for p in sorted(GAME.glob("*.mpk")):
        raw = p.read_bytes()
        s = sum(len(m.group()) for m in re.finditer(rb"[\x20-\x7e]{4,}", raw))
        rows.append((s / len(raw), s, p.name, len(raw)))
    for frac, s, n, sz in sorted(rows, reverse=True):
        say(f"   {n:14s} size={sz:10d} ascii={s:9d} frac={frac:.4f}")

    OUT.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
