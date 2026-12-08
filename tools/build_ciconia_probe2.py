#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe Ciconia: text volume per `*label` (act / episode / fragment).

Linear scan is enough here: NScripter lays the script out as one big label
table, so "the last label seen before this `langjp` line" is the act the line
belongs to.  Counts only; the real builder re-parses page-by-page.
"""
from __future__ import annotations

import re
import sys
from collections import Counter, OrderedDict
from pathlib import Path

SRC = Path(r"F:\Galgame\_extract\033-Ciconia\Ciconia When They Cry Phase 1\pscript.dat")
XOR = 0x84
LABEL = re.compile(r"^\*([A-Za-z0-9_]+)")
STRUCT = re.compile(r"^(prologue|act\d+|umi[678]_\d+|flagment.*|fragment.*)$", re.I)


def main() -> int:
    ls = bytes(b ^ XOR for b in SRC.read_bytes()).decode("utf-8", "replace").splitlines()
    cur = "<head>"
    per = OrderedDict()
    order: list[str] = []
    for l in ls:
        s = l.strip()
        m = LABEL.match(s)
        if m:
            cur = m.group(1)
            if cur not in per:
                per[cur] = [0, 0]
                order.append(cur)
        if s.startswith("langjp"):
            body = s[len("langjp"):].lstrip("^").strip()
            if body.startswith("【"):
                per.setdefault(cur, [0, 0])[0] += 1
            else:
                per.setdefault(cur, [0, 0])[0] += 1
                per[cur][1] += len(body)
    print("labels:", len(order))
    total = 0
    for k in order:
        n, ch = per[k]
        if n:
            print(f"{k:<28} lines={n:>5} chars={ch:>7}")
        total += ch
    print("total langjp chars:", total)
    struct = [k for k in order if STRUCT.match(k)]
    print("\nstructural labels:", len(struct))
    print(struct)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
