#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""058-Demonbane: classify the flat book's scenes against the real script graph.

Reads the existing `058-Demonbane.json` (never writes it), pairs every `part`
block with the scene it came from, and labels the block by which heroine-flag
states can reach that script:

    common    heroine flag still unset, or all three routes pass through
    al/le/ru  exclusive to one route
    al+ru     shared by exactly two routes
    extra     not on the story graph at all (menu / system / recollection)

Output is a TSV so the counts can be diffed; `--detail` adds per-scene rows.
"""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import build_demonbane_graph as G  # noqa: E402
from build_demonbane_source import RECORD  # noqa: E402

BANNER = re.compile(r"^\s*【(File\s*\d+[^】]*)】")


def book_blocks() -> list[tuple[str, list[dict]]]:
    """[(scene stem, records)] in the flat book's own order."""
    d = json.loads(RECORD.read_text(encoding="utf-8"))
    blocks: list[tuple[str, list[dict]]] = []
    for rec in d["records"]:
        if rec["kind"] == "part":
            blocks.append((rec["text"], []))
        elif rec["kind"] == "section":
            continue          # chapter banner: re-emitted by the builder
        elif blocks:
            blocks[-1][1].append(rec)
        else:
            raise SystemExit(f"record before the first part: {rec}")
    return blocks


def classify(states: dict[int, int] | None) -> str:
    if not states:
        return "extra"
    hs = set(states)
    if hs == {0} or {1, 2, 3} <= hs:
        return "common"
    if hs == {0, 1}:
        return "al"
    if hs == {0, 2}:
        return "le"
    if hs == {0, 3}:
        return "ru"
    named = [r for r, h in G.ROUTES.items() if h in hs]
    return "+".join(named) if named else "extra"


def main() -> int:
    detail = "--detail" in sys.argv
    scripts = G.load_scripts()
    by_key = {s.key: s for s in scripts}
    reach = G.reach_by_heroine(scripts)
    order = {s.key: i for i, s in enumerate(scripts)}
    blocks = book_blocks()
    totals: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    rows = []
    for stem, recs in blocks:
        key = G.ascii_stem(stem)
        cls = classify(reach.get(key))
        chars = sum(len(r["text"]) for r in recs)
        sc = by_key.get(key)
        banner = ""
        if sc:
            for line in sc.text.splitlines():
                m = BANNER.match(line)
                if m:
                    banner = m.group(1).strip()
        rows.append(
            {
                "idx": order.get(key, 10**6),
                "stem": stem,
                "key": key,
                "cls": cls,
                "states": "/".join(str(h) for h in sorted(reach.get(key, {}))),
                "records": len(recs),
                "chars": chars,
                "choices": len(sc.choices) if sc else 0,
                "choice_text": " | ".join(o for _n, opts in sc.choices for o in opts) if sc else "",
                "sets_heroine": sc.sets_heroine if sc else 0,
                "banner": banner,
                "chain": [(c or "else", t) for c, t in sc.chain] if sc else [],
            }
        )
        totals[cls][0] += 1
        totals[cls][1] += chars
    rows.sort(key=lambda r: r["idx"])
    print("=== 按类小计 ===")
    for cls in sorted(totals):
        n, ch = totals[cls]
        print(f"{cls:<10} {n:>4} 幕 {ch:>8} 字")
    print(f"合计 {sum(n for n, _ in totals.values())} 幕 {sum(c for _, c in totals.values())} 字")
    if detail:
        print("\n=== 明细 ===")
        for r in rows:
            print(
                f"{r['idx']:4d} {r['key']:<18} {r['cls']:<7} h={r['states']:<9} "
                f"{r['records']:>4}段 {r['chars']:>6}字 ch={r['choices']} "
                f"hset={r['sets_heroine']} {r['banner']}"
            )
            if r["choices"]:
                print(f"       C: {r['choice_text']}")
            if r["chain"]:
                print(f"       -> {' '.join(f'{c}:{t}' for c, t in r['chain'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
