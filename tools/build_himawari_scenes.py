#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe: per-`.cst` structure table for 024-Himawari.

Reads `update02.int` (unencrypted KIF) and prints, for every `.cst` entry, the
scene's own metadata: name, message count, chars, top speakers, first line.
Redirect stdout to JSON; the build script reads the same archive through
`extract_cs2` helpers instead of duplicating parsing.
"""
from __future__ import annotations

import collections
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import extract_cs2 as X  # noqa: E402

ARCHIVE = Path(r"F:\Galgame\_extract\024-Himawari\Himawari - The Sunflower -\update02.int")


def main() -> int:
    raw, ents = X.read_kif(ARCHIVE)
    cst = [e for e in ents if e["name"].lower().endswith(b".cst")]
    rows = []
    for e in cst:
        name = e["name"].decode("cp932", "replace")
        recs, enc, nlines = X.scene_records(raw, e)
        spk = collections.Counter(r["speaker"] for r in recs if r["speaker"])
        rows.append({
            "name": name,
            "recs": len(recs),
            "chars": sum(len(r["text"]) for r in recs),
            "enc": enc,
            "lines": nlines,
            "speakers": dict(spk.most_common(6)),
            "first": recs[0]["text"][:70] if recs else "",
            "last": recs[-1]["text"][:70] if recs else "",
        })
    print(json.dumps(rows, ensure_ascii=False, indent=0))
    print(f"# cst={len(cst)} nonempty={sum(1 for r in rows if r['recs'])}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
