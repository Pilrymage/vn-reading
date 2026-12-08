#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""058-Demonbane: the flag evidence behind the tree (read-only report).

One pass over `nss.npa`; prints the affection counters, the route lock, the
ending flags and every `SetChoice` menu with the scene each option jumps to.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import build_demonbane_graph as G  # noqa: E402

ASSIGN = re.compile(r"\$([^\s=<>!+\-*/&|(){}]{1,24})\s*=(?!=)")
STORY = re.compile(r"^(d|ep_|endcomp)")
INTERESTING = ("$傾儖", "$儔僀僇", "$椱棡", "$僸儘僀儞", "$塮夋", "$傾僩儔僋", "$傾儖俫",
               "$僩儔儁僝僿僪儘儞傪寕偮", "#", "僄儞僪", "夞憐")


def main() -> int:
    scripts = G.load_scripts()
    print("== 好感计数 / 路线旗标的赋值原文 ==")
    for sc in scripts:
        for line in sc.text.splitlines():
            s = line.strip()
            if s.startswith("//"):
                continue
            if ASSIGN.search(s) and any(v in s for v in ("$傾儖", "$儔僀僇", "$椱棡", "$僸儘僀儞",
                                                       "$塮夋", "$傾僩儔僋", "$傾儖俫")):
                print(f"  {sc.key:<14} {s[:120]}")
    print("\n== d0705 / d0709 / d0723 的分线条件 ==")
    for sc in scripts:
        if sc.key in ("d0705", "d0709", "d0723", "d0714", "d1502al_51", "d1513ru_01"):
            for cond, tgt in sc.chain:
                print(f"  {sc.key:<12} [{cond}] -> {tgt}")
    print("\n== 条件里带「エンド／回想」旗标的场景 ==")
    seen = set()
    for sc in scripts:
        for line in sc.text.splitlines():
            s = line.strip()
            if s.startswith("//") or "if(" not in s:
                continue
            if any(x in s for x in ("僄儞僪", "夞憐", "僩儔儁僝")):
                if sc.key in seen and "#" not in s:
                    continue
                print(f"  {sc.key:<14} {s[:130]}")
                seen.add(sc.key)
    print("\n== endcomp 的结束判定 ==")
    for sc in scripts:
        if sc.key == "endcomp":
            for cond, tgt in sc.chain:
                print(f"  [{cond}] -> {tgt or '(End)'}")
    print("\n== SetChoice 菜单 ==")
    for sc in scripts:
        if not sc.choices:
            continue
        targets = {}
        for cond, tgt in sc.chain:
            if cond and cond != "always" and "==" in cond:
                tail = cond.rsplit("==", 1)[-1].strip()
                if tail.isdigit():
                    targets[int(tail)] = tgt
        opts = " / ".join(o for _n, o in sc.choices for o in o)
        print(f"  {sc.key:<14} {opts}")
        for k, t in sorted(targets.items()):
            print(f"      {k} -> {t}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
