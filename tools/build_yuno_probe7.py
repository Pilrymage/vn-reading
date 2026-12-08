#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""YU-NO: text-level duplication between script families.

Byte hashes differ (each world has its own voice file names), so compare the
visible text instead: two scripts with identical text are the same scene printed
for two worlds. This measures how much each pair of routes shares.
"""
from __future__ import annotations

import hashlib
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_ai5 import Ai5Arc  # noqa: E402
from extract_yuno import text_runs, clean  # noqa: E402

BASE = Path(r"F:\Galgame\_extract\014-YU-NO\YU-NO")


def family(name: str) -> str:
    stem = name.rsplit(".", 1)[0]
    if re.match(r"^\d", stem) and not stem.endswith("I"):
        return "NUM"
    if re.match(r"^\d+I", stem):
        return "NUM-I"
    if stem.startswith("D_A"):
        return "D_A"
    if stem.startswith("D_B"):
        return "D_B"
    if stem.startswith("D_C"):
        return "D_C"
    if stem.startswith("SP"):
        return "SP"
    if stem in ("CROS", "CROSMAIN", "CROSS", "CROG") or stem.startswith("CROS_"):
        return "CROS"
    if stem.startswith("WARP"):
        return "WARP"
    if stem.startswith("MAP") or stem in ("MAPSTART", "MENUMAP"):
        return "MAP"
    m = re.match(r"^([A-Z]+)", stem)
    return m.group(1) if m else "?"


def main() -> int:
    arc = Ai5Arc(BASE / "vMES.ARC")
    sig: dict[str, str] = {}
    chars: dict[str, int] = {}
    fam_chars: Counter = Counter()
    for e in arc.entries:
        runs = [clean(s) for _, s in text_runs(arc.read(e))]
        body = "\n".join(r for r in runs if r)
        sig[e["name"]] = hashlib.sha1(body.encode()).hexdigest()
        chars[e["name"]] = len(body)
        fam_chars[family(e["name"])] += len(body)
    groups: dict[str, list[str]] = defaultdict(list)
    for n, s in sig.items():
        groups[s].append(n)
    dups = {s: ns for s, ns in groups.items() if len(ns) > 1}
    print(f"text-identical groups: {len(dups)} covering {sum(len(v) for v in dups.values())} scripts")
    pair: Counter = Counter()
    for ns in dups.values():
        fams = sorted({family(n) for n in ns})
        for i in range(len(fams)):
            for j in range(i + 1, len(fams)):
                pair[(fams[i], fams[j])] += 1
    print("\ncross-family identical pairs:")
    for (a, b), c in pair.most_common(40):
        print(f"  {a:<6} == {b:<6} {c:>3}")
    print("\nlargest identical groups:")
    for s, ns in sorted(dups.items(), key=lambda kv: -chars[kv[1][0]])[:20]:
        print(f"  {chars[ns[0]]:>6} chars: {sorted(ns)}")
    print("\nfamily chars:", dict(sorted(fam_chars.items(), key=lambda kv: -kv[1])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
