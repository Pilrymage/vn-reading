#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""YU-NO (AI5WIN) inter-script reference graph, read out of the bytecode.

A jump to another scene stores the target script name as a lowercase ASCII
NUL-terminated string (`01_02.mes`) right where the engine picks it up. Every
such string that names an archive entry is a control-flow edge.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_ai5 import Ai5Arc  # noqa: E402

BASE = Path(r"F:\Galgame\_extract\014-YU-NO\YU-NO")
OUT = Path(__file__).resolve().parent.parent / "data" / "engine_trials" / "struct_yuno.json"
MESREF = re.compile(rb"(?<![0-9a-z_])([0-9a-z][0-9a-z_]{1,12}\.mes)(?![0-9a-z_])", re.I)


def main() -> int:
    arc = Ai5Arc(BASE / "vMES.ARC")
    names = {e["name"] for e in arc.entries}
    lower = {n.lower(): n for n in names}
    raw_cache: dict[str, bytes] = {}
    edges: dict[str, list[str]] = {}
    for e in arc.entries:
        raw = arc.read(e)
        raw_cache[e["name"]] = raw
        tgts = []
        for m in MESREF.finditer(raw):
            t = m.group(1).decode("ascii").lower()
            real = lower.get(t)
            if real and real != e["name"] and real not in tgts:
                tgts.append(real)
        edges[e["name"]] = tgts
    with_ref = [k for k, v in edges.items() if v]
    print(f"scripts: {len(edges)}; with out-edges: {len(with_ref)}; edges: {sum(len(v) for v in edges.values())}")
    for k in list(with_ref)[:15]:
        print(f"  {k:<14} -> {edges[k]}")
    indeg = Counter(t for v in edges.values() for t in v)
    print("\ntop in-degree:", indeg.most_common(10))
    no_in = [k for k in edges if indeg[k] == 0]
    print(f"no in-edge ({len(no_in)}): {sorted(no_in)}")
    sinks = [k for k, v in edges.items() if not v]
    print(f"sinks ({len(sinks)}): {sorted(sinks)[:40]}")
    # dump raw sizes too
    sizes = {k: len(v) for k, v in raw_cache.items()}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({
        "arc": str(BASE / "vMES.ARC"),
        "entries": sorted(edges),
        "edges": edges,
        "sizes": sizes,
        "indegree": dict(indeg),
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n-> {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
