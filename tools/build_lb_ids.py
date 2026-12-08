#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Dump per-scene identifiers found in 078-LB's bytecode arguments.

Read-only. Prints, for every scene block that carries text:

* the ASCII tokens passed to commands (scene-name strings such as `BS_DTA0514`,
  flag names, image names);
* every `0x04:0x0000` string (the date banner, `５月１４日(月)`);
* tokens that occur in more than one scene (candidate route switches).

Usage: python build_lb_ids.py [--common] [--all]
"""
from __future__ import annotations

import collections
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_lb_graph as G  # noqa: E402

TOKEN = re.compile(rb"[A-Za-z][A-Za-z0-9_]{3,}")


def main() -> int:
    w = G.walk_all()
    scenes = sorted(w)
    per = {}
    for idx in scenes:
        toks = collections.Counter()
        dates = set()
        for (m, f), raw in w[idx].args:
            for t in TOKEN.findall(raw):
                toks[t.decode("ascii", "replace")] += 1
            if (m, f) == (0x04, 0x0000):
                for chunk in re.findall(rb'"([^"]*)"', raw) or [raw]:
                    try:
                        dates.add(chunk.decode("cp932"))
                    except UnicodeDecodeError:
                        pass
        per[idx] = (toks, dates)

    print("=== per-scene date banners (0x04:0x0000) ===")
    for idx in scenes:
        toks, dates = per[idx]
        if dates:
            print(f"{idx:5d}  {' | '.join(sorted(dates))}")

    print()
    print("=== per-scene tokens (top 8, content scenes only) ===")
    for idx in scenes:
        toks, dates = per[idx]
        if not toks:
            continue
        print(f"{idx:5d}  " + "  ".join(f"{t}" for t, _n in toks.most_common(8)))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
