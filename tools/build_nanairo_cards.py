#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Per-`*.MES` content card for 090: first/last lines + speaker histogram.

Used to decide which container file belongs to which route / chapter.  Prints
one line per file so the whole 125-file layout fits on a screen.
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_nanairo as B  # noqa: E402


def main() -> None:
    blob = B.SRC.read_bytes()
    nodes = B.node_table(blob)
    sized = [n for n in nodes if n["size"]]
    base = len(blob) - sum(n["size"] for n in sized)
    cursor = base
    for n in nodes:
        n["start"], n["end"] = cursor, cursor + n["size"]
        cursor = n["end"]
    recs = B.build_pos(B.runs_pos(blob))
    idx = 0
    for r in recs:
        p = r["pos"]
        while idx + 1 < len(nodes) and nodes[idx]["end"] <= p:
            idx += 1
        r["owner"] = nodes[idx]["name"]

    groups = collections.OrderedDict()
    for r in recs:
        groups.setdefault(r["owner"], []).append(r)

    want = sys.argv[1] if len(sys.argv) > 1 else "NANAIRO"
    for name, rs in groups.items():
        if not name.startswith(want):
            continue
        spk = collections.Counter(r["speaker"] for r in rs if r["speaker"])
        top = "、".join(f"{k}:{v}" for k, v in spk.most_common(4)) or "-"
        first = next((r["text"] for r in rs if len(r["text"]) > 8), "-")
        last = rs[-1]["text"] if rs else "-"
        print(f"\n=== {name}  {len(rs)} 段 / {sum(len(r['text']) for r in rs)} 字")
        print(f"  spk {top}")
        print(f"  head {first[:90]}")
        print(f"  tail {last[:90]}")


if __name__ == "__main__":
    main()
