#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""058-Demonbane (斬魔大聖デモンベイン, N2System) — real branch structure.

The flat book was produced by `extract_nitronpa.py`: one `part` per `.nss` file
in archive order, then that file's `<PRE>` prose.  The scripts themselves carry
the routing, and this module reads it *as code*, not as a guess:

    //▼次のGameName
    if($ヒロイン==1){  $GameName = "d0710al.nss"; }
    else if($ヒロイン==2){ $GameName = "d0710le.nss"; }
    else if($ヒロイン==3){ $GameName = "d0710ru_01.nss"; }
    else {             $GameName = "d0710ru_01.nss"; }

Two things about the text have to be handled or the routing reads wrong:

* `$var` names inside the code are CP932 bytes behind a GBK body, so they arrive
  mojibaked (ヒロイン -> 僸儘僀儞).  They are matched by their mojibake spelling.
* The route flag is *state*, not a per-run assumption: `d0705` picks one of
  `d0706al/le/ru` from the affection counters, and only those three files assign
  `$ヒロイン`.  So reachability is computed over (scene, heroine) pairs.

Conditions other than the heroine flag (recollection mode, affection counters,
second-playthrough flags) are treated as unknown and both sides are followed;
that over-approximates each route rather than inventing a split.
"""
from __future__ import annotations

import re
import sys
from collections import defaultdict
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import build_demonbane_source as S  # noqa: E402

# ヒロイン (the route selector) and 回想モード (memory-replay mode) as they
# appear inside the code after GBK decoding of CP932 bytes.
HEROINE_MOJI = "\u50f8\u5118\u50c0\u511e"
RECALL_MOJI = "\u591e\u6190\u510c\u4e55\u50ea"
HEROINE_IDS = ("\u30d2\u30ed\u30a4\u30f3", HEROINE_MOJI)
RECALL_IDS = ("\u56de\u60f3\u30e2\u30fc\u30c9", RECALL_MOJI)

ROUTES = {"al": 1, "le": 2, "ru": 3}
ROUTE_NAMES = {"al": "アル・アジフ", "le": "レイカ", "ru": "瑠璃"}

IF_ASSIGN = re.compile(r'^\s*(?:\}\s*)?if\s*\(([^)]*)\)\s*\{\s*\$GameName\s*=\s*"([^"]*)"')
ELSE_IF_ASSIGN = re.compile(r'^\s*(?:\}\s*)?else\s+if\s*\(([^)]*)\)\s*\{\s*\$GameName\s*=\s*"([^"]*)"')
ELSE_ASSIGN = re.compile(r'^\s*(?:\}\s*)?else\s*\{\s*\$GameName\s*=\s*"([^"]*)"')
BARE_ASSIGN = re.compile(r'^\s*\$GameName\s*=\s*"([^"]*)"')
HEROINE_SET = re.compile(re.escape(HEROINE_MOJI) + r"\s*=\s*(\d)\s*;")
SETCHOICE = re.compile(r"SetChoice(\d\d)\s*\(([^;]*)\)\s*;")
STRLIT = re.compile(r'"((?:[^"\\]|\\.)*)"')


def ascii_stem(raw: str) -> str:
    """`d0206_01立ちふさがる.nss` -> `d0206_01`; targets are CP932 read as GBK."""
    m = re.match(r"([A-Za-z0-9_]+)", raw)
    return m.group(1) if m else ""


def chain(text: str) -> list[tuple[str | None, str]]:
    """The `$GameName` chain of one script, in source order.

    Returns [(condition, target)] where condition is None for the `else` arm
    (meaning: only when every earlier arm failed).
    """
    out: list[tuple[str | None, str]] = []
    for line in text.splitlines():
        m = IF_ASSIGN.match(line) or ELSE_IF_ASSIGN.match(line)
        if m:
            out.append((m.group(1).strip(), ascii_stem(m.group(2))))
            continue
        m = ELSE_ASSIGN.match(line)
        if m:
            out.append((None, ascii_stem(m.group(1))))
            continue
        m = BARE_ASSIGN.match(line)
        if m:
            out.append(("always", ascii_stem(m.group(1))))
    return [e for e in out if e[1]]


def heroine_id(line_cond: str) -> str | None:
    return next((h for h in HEROINE_IDS if h in line_cond), None)


def is_recall(cond: str) -> bool:
    return any(r in cond for r in RECALL_IDS)


def eval_cond(cond: str, heroine: int) -> str:
    """'true' / 'false' / 'unknown' for one arm of the chain, given the state."""
    if cond == "always":
        return "true"
    if is_recall(cond):
        return "false"
    hid = heroine_id(cond)
    if hid:
        # every arm here is a single `== k` test
        m = re.search(re.escape(hid) + r"\s*==\s*(\d)", cond)
        if m:
            return "true" if heroine == int(m.group(1)) else "false"
        m = re.search(re.escape(hid) + r"\s*!=\s*(\d)", cond)
        if m:
            return "true" if heroine != int(m.group(1)) else "false"
    return "unknown"


def edges_for(cond_chain: list[tuple[str | None, str]], heroine: int) -> set[str]:
    out: set[str] = set()
    for cond, tgt in cond_chain:
        if cond is None:
            out.add(tgt)          # the else arm stays possible
            break
        v = eval_cond(cond, heroine)
        if v == "true":
            out = {tgt}
            break
        if v == "unknown":
            out.add(tgt)          # both this and any later arm are possible
    return out


class Script:
    __slots__ = ("stem", "key", "text", "chain", "choices", "sets_heroine", "chars")

    def __init__(self, stem: str, text: str):
        self.stem = stem
        self.key = ascii_stem(stem)
        self.text = text
        self.chain = chain(text)
        self.choices = [
            (int(m.group(1)), [s for s in STRLIT.findall(m.group(2)) if s])
            for m in SETCHOICE.finditer(text)
        ]
        m = HEROINE_SET.search(text)
        self.sets_heroine = int(m.group(1)) if m else 0
        self.chars = len(text)


def load_scripts() -> list[Script]:
    docs, codec = S.decode_all()
    return [Script(stem, text) for stem, text in docs]


def reach_by_heroine(scripts: list[Script]) -> dict[int, dict[str, int]]:
    """scene -> {heroine value: shortest depth} for every reachable state."""
    by_key: dict[str, Script] = {}
    for sc in scripts:
        by_key.setdefault(sc.key, sc)
    state_depth: dict[tuple[str, int], int] = {}
    queue: list[tuple[str, int, int]] = [("d0100_01", 0, 0)]
    while queue:
        key, h, depth = queue.pop(0)
        if (key, h) in state_depth:
            continue
        state_depth[(key, h)] = depth
        sc = by_key.get(key)
        if not sc:
            continue
        h2 = sc.sets_heroine or h
        for tgt in edges_for(sc.chain, h):
            if (tgt, h2) not in state_depth:
                queue.append((tgt, h2, depth + 1))
    out: dict[str, dict[int, int]] = defaultdict(dict)
    for (key, h), depth in state_depth.items():
        out[key][h] = depth
    return out


def main() -> int:
    scripts = load_scripts()
    reach = reach_by_heroine(scripts)
    mode = sys.argv[1] if len(sys.argv) > 1 else "summary"

    if mode == "summary":
        print(f"scripts={len(scripts)} reachable={len(reach)}")
        by_heroine = {h: {k for k, d in reach.items() if h in d} for h in (0, 1, 2, 3)}
        for h, s in by_heroine.items():
            print(f"  heroine={h}: {len(s)} scenes")
        for r, h in ROUTES.items():
            others = [x for x in (1, 2, 3) if x != h]
            only = by_heroine[h] - by_heroine[others[0]] - by_heroine[others[1]]
            print(f"  {r}: exclusive {len(only)}")
        unset = by_heroine[0]
        print(f"  reached with the flag still unset: {len(unset)}")
        print("\n  not reachable:", " ".join(sorted({s.key for s in scripts} - set(reach))))
        # where does heroine get locked?
        for sc in scripts:
            if sc.sets_heroine:
                print(f"  heroine={sc.sets_heroine} set in {sc.stem}")
    elif mode == "table":
        order = {sc.key: i for i, sc in enumerate(scripts)}
        rows = sorted(reach, key=lambda k: order.get(k, 10**6))
        for key in rows:
            sc = next((s for s in scripts if s.key == key), None)
            states = "/".join(str(h) for h in sorted(reach[key]))
            print(f"{order[key]:4d} {key:<18} h={states:<8} chars={sc.chars if sc else 0:>6}")
    elif mode == "chain":
        want = set(sys.argv[2:])
        for sc in scripts:
            if want and sc.key not in want and sc.stem not in want:
                continue
            print(f"\n## {sc.stem}  sets_heroine={sc.sets_heroine}")
            for n, opts in sc.choices:
                print(f"   C{n}: " + " | ".join(opts))
            for cond, tgt in sc.chain:
                print(f"   -> {tgt:<18} [{cond}]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
