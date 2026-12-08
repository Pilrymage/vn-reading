#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Read-only probe: what is inside the 080 / 026 flat records and on disk.

No writes.  Used while deciding the tree shape; kept as evidence.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

DATA = Path(__file__).resolve().parent.parent / "data"
REC = DATA / "nitro_records"
TEXT_KINDS = {"speech", "narration", "choice", "text"}


def load(root: str) -> dict:
    return json.loads((REC / f"{root}.json").read_text(encoding="utf-8"))


def skeleton(root: str) -> None:
    d = load(root)
    print(f"===== {root}  records={len(d['records'])} stats={d['stats']}")
    for i, r in enumerate(d["records"]):
        if r["kind"] in ("part", "section"):
            print(f"  [{i:6}] {r['kind']:7} {r['text'][:80]}")


def spread(root: str) -> None:
    """Where the body text sits relative to part/section markers."""
    d = load(root)
    cur_part = "-"
    cur_sec = "-"
    agg: dict[str, list] = defaultdict(lambda: [0, 0])
    for r in d["records"]:
        if r["kind"] == "part":
            cur_part = r["text"]
        elif r["kind"] == "section":
            cur_sec = r["text"]
        elif r["kind"] in TEXT_KINDS:
            k = f"{cur_part} | {cur_sec}"
            agg[k][0] += 1
            agg[k][1] += len(r["text"])
    for k, (n, c) in agg.items():
        print(f"  {n:7} 段 {c:8} 字   {k}")
    print(f"  total {sum(v[0] for v in agg.values())} 段 "
          f"{sum(v[1] for v in agg.values())} 字 / {len(agg)} 块")


def ps3_files() -> None:
    p = Path(r"F:\Galgame\_extract\026-Hapymaher\ハピメア\mai\sc")
    files = sorted(x.stem for x in p.glob("*.ps3"))
    print(f"ps3 files: {len(files)}")
    pref = Counter(re.match(r"[a-z]+", f).group(0) if re.match(r"[a-z]+", f) else "?" for f in files)
    print("prefixes:", sorted(pref.items(), key=lambda kv: -kv[1]))
    for pre in sorted(pref):
        hits = [f for f in files if f.startswith(pre)]
        print(f"  {pre:9} {len(hits):3}  {hits[:8]}{' ...' if len(hits) > 8 else ''}")


def arc_files() -> None:
    p = Path(r"F:\Galgame\_extract\080-Kira Kira\KIRA☆KIRA 煌煌舞台")
    if not p.exists():
        print("no kira dira", p)
        return
    for x in sorted(p.iterdir()):
        if x.is_file():
            print(f"  {x.name:28} {x.stat().st_size:>12,}")
    for x in sorted(p.iterdir()):
        if x.is_dir():
            print(f"  [dir] {x.name}")


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "skel026"
    if what == "skel026":
        skeleton("026-Hapymaher")
    elif what == "skel080":
        skeleton("080-Kira Kira")
    elif what == "spread026":
        spread("026-Hapymaher")
    elif what == "spread080":
        spread("080-Kira Kira")
    elif what == "ps3":
        ps3_files()
    elif what == "arc":
        arc_files()
