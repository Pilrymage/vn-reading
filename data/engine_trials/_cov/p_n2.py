#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Coverage probe: N2System .npa — scripts in the index vs scripts with prose.

029-Totono / 058-Demonbane emit one `part` per .nss that produced records, so a
script that silently yields nothing is exactly the 063 failure mode.  This walk
prints, per script, whether its `<PRE>` blocks carry display text at all.
"""
from __future__ import annotations

import re
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))

import engine_npa as N  # noqa: E402
import extract_nitronpa as X  # noqa: E402

PRE = re.compile(r"<PRE\b[^>]*>(.*?)</PRE>", re.S | re.I)
E = Path(r"F:\Galgame\_extract")

JOBS = [
    ("029-Totono", E / "029-Totono" / "nss.npa"),
    ("058-Demonbane", E / "058-Demonbane" / "nss.npa"),
]

for book, path in JOBS:
    print(f"#### {book}  {path}")
    blobs, codec = X.load_archive(path)
    total = len(blobs)
    no_pre = no_text = with_text = 0
    chars = 0
    examples = []
    for name, blob in blobs:
        text = X.decode_nss(blob, codec)
        if not PRE.search(text):
            no_pre += 1
            continue
        recs = X.parse_nss(text, codec)
        if not recs:
            no_text += 1
            if len(examples) < 8:
                examples.append((name, len(blob)))
            continue
        with_text += 1
        chars += sum(len(r["text"]) for r in recs if r.get("text"))
    print(f"   scripts={total} with_text={with_text} coverage={with_text / max(total, 1):.3f}")
    print(f"   no_PRE_block={no_pre} PRE_but_no_text={no_text} chars={chars}")
    if examples:
        print(f"   PRE-but-empty sample={examples}")
