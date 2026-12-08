#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Print the part/section skeleton of a records file (read-only).

  python build_yumemiru_skeleton.py "106-Yume Miru Kusuri-tree"
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data" / "nitro_records"


def main(argv: list[str]) -> int:
    root = argv[1] if len(argv) > 1 else "106-Yume Miru Kusuri-tree"
    d = json.loads((DATA / f"{root}.json").read_text(encoding="utf-8"))
    recs = d["records"]
    print("root:", d["root"], "stats:", d["stats"])
    chars = 0
    for i, r in enumerate(recs):
        if r["kind"] in ("part", "section"):
            print(f"{i:6d} {r['kind']:<8} chars_before={chars:7d}  {r['text']}")
        elif r["kind"] in ("speech", "narration", "choice", "text"):
            chars += len(r["text"])
    print("total body chars:", chars)
    return 0


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    raise SystemExit(main(sys.argv))
