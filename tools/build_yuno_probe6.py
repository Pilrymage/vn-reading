#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""YU-NO: which scripts are byte-identical across world families?

If two letter families share most of their room scripts verbatim, they are the
same world with a different story branch, not two unrelated routes. This is the
cheapest objective handle on the parallel-world layout.
"""
from __future__ import annotations

import hashlib
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_ai5 import Ai5Arc  # noqa: E402

BASE = Path(r"F:\Galgame\_extract\014-YU-NO\YU-NO")


def family(name: str) -> str:
    stem = name.rsplit(".", 1)[0]
    if re.match(r"^\d", stem):
        return "NUM"
    if stem.startswith("D_"):
        return "D_" + stem[2]
    if stem.startswith("SP"):
        return "SP"
    m = re.match(r"^([A-Z]+)", stem)
    return m.group(1) if m else "?"


def room(name: str) -> str:
    stem = name.rsplit(".", 1)[0]
    fam = family(name)
    if fam == "NUM":
        return stem.split("_")[0].rstrip("I")
    if fam.startswith("D_"):
        return stem[2:].split("_")[0].rstrip("I")
    return re.sub(r"^[A-Z]+_?", "", stem).split("_")[0].rstrip("I")


def main() -> int:
    arc = Ai5Arc(BASE / "vMES.ARC")
    h: dict[str, str] = {}
    fams: dict[str, Counter] = defaultdict(Counter)
    for e in arc.entries:
        raw = arc.read(e)
        d = hashlib.sha1(raw).hexdigest()
        h[e["name"]] = d
        fams[family(e["name"])][d] += 1
    by_hash: dict[str, list[str]] = defaultdict(list)
    for n, d in h.items():
        by_hash[d].append(n)
    dup = {d: ns for d, ns in by_hash.items() if len(ns) > 1}
    print(f"scripts {len(h)}; distinct hashes {len(by_hash)}; duplicated groups {len(dup)}"
          f" covering {sum(len(v) for v in dup.values())} scripts")
    for d, ns in sorted(dup.items(), key=lambda kv: -len(kv[1]))[:25]:
        print(f"  x{len(ns)}: {sorted(ns)}")
    # room-level match: same room number, different family, same bytes?
    seen: dict[int, dict[str, str]] = defaultdict(dict)
    for e in arc.entries:
        seen[int(room(e["name"])) if room(e["name"]).isdigit() else -1][family(e["name"])] = h[e["name"]]
    print("\nroom-number families sharing identical bytes:")
    for r in sorted(seen):
        if r < 0:
            continue
        d = seen[r]
        if len(d) > 1 and len({v for v in d.values()}) < len(d):
            groups = defaultdict(list)
            for f, v in d.items():
                groups[v].append(f)
            print(f"  room {r:>2}: " + " == ".join("/".join(sorted(g)) for g in groups.values() if len(g) > 1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
