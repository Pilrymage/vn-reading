#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Report speaker coverage of the produced record file (dev aid)."""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

P = Path(r"D:\github\vn-reading\data\nitro_records\087-Angel Beats! First Beat.json")


def main() -> None:
    d = json.loads(P.read_text(encoding="utf-8"))
    kinds = collections.Counter(r["kind"] for r in d["records"])
    print("kinds:", dict(kinds))
    print("stats:", d["stats"])
    spk = collections.Counter(r["speaker"] for r in d["records"] if r["kind"] == "speech")
    named = sum(v for k, v in spk.items() if k)
    total = kinds["speech"]
    print(f"speech={total} named={named} ({100 * named / max(1, total):.1f}%) "
          f"distinct_named={len([k for k in spk if k])}")
    print("top speakers:", spk.most_common(12))
    n = 0
    for r in d["records"]:
        if r["kind"] == "speech" and r["speaker"] and n < 6:
            print("  S", r["speaker"], "|", r["text"][:56])
            n += 1
    print("  -- narration sample --")
    n = 0
    for r in d["records"]:
        if r["kind"] == "narration" and n < 3:
            print("  N |", r["text"][:56])
            n += 1


if __name__ == "__main__":
    main()
