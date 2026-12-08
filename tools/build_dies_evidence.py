#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""057 Dies irae: evidence dump -- per-block message ranges, location cards,
speakers and the jump graph between top-level blocks.

Read-only analysis helper for `build_dies_tree.py`; nothing is written.
"""
from __future__ import annotations

import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import build_dies_source as S  # noqa: E402

TOP = re.compile(r"^(r_0|r_[1-6]|r_ru|r_3v2|(?:ka|ke|ma|re)_\d+)$")


def cards(d: S.Dies):
    """MALIE_LABLE call -> the seg3 string loaded just before it."""
    out = []
    pending = None
    for pos, op, name, val in S.decode(d.code):
        if op in (0x09, 0x0A, 0x0C):
            pending = val
        elif op in (0x2D, 0x03):
            idx = val[0] if isinstance(val, tuple) else val
            if idx == S.FUNC_MALIE_LABLE and pending is not None:
                s = d.strings[pending] if 0 <= pending < len(d.strings) else ""
                out.append((pos, s))
            pending = None
    return out


def main() -> int:
    d = S.Dies()
    print(f"messages={len(d.messages)} owners={len(d.per_label)} contiguous={d.contiguous}")

    groups: dict[str, list[int]] = defaultdict(list)
    for nm, idx in d.per_label.items():
        g = "pro" if nm.startswith("r_0") else nm
        if nm.startswith("r_3v2"):
            g = "r_3v2"
        elif nm.startswith("r_ru"):
            g = "r_ru"
        elif re.match(r"^r_[1-6]_", nm):
            g = nm[:3]
        else:
            m = re.match(r"^((?:ka|ke|ma|re)_\d+)", nm)
            if m:
                g = m.group(1)
        groups[g].extend(idx)

    card_list = cards(d)
    # card -> owning label
    by_label: dict[str, list[str]] = defaultdict(list)
    for pos, s in card_list:
        by_label[d.owner(pos)].append(s)

    print("\n== blocks (code order) ==")
    order = sorted(groups.items(), key=lambda kv: min(kv[1]))
    for g, idx in order:
        cs = sorted(by_label.get(g, []))
        print(f"{g:8} {min(idx):6d}-{max(idx):6d} n={len(idx):5d} "
              f"chars={d.chars_of(idx):7d}  cards={len(cs)} {cs[:4]}")
    print("\n== sub-scenes of the branch blocks ==")
    for g in ("ka_7", "ma_7", "r_ru", "r_3v2"):
        subs = [(nm, v) for nm, v in d.per_label.items() if nm.startswith(g + "_") or nm == g]
        subs.sort(key=lambda kv: kv[1][0])
        print(f"-- {g}: {len(subs)} sub-scenes")
        for nm, v in subs:
            print(f"   {v[0]:6d}-{v[-1]:6d} n={len(v):5d} {nm:22} {sorted(by_label.get(nm, []))[:2]}")

    print("\n== top-level jump graph ==")
    off2name = {o: n for o, n in zip(d.lab_off, d.lab_name)}
    tops = {o: n for o, n in off2name.items() if TOP.match(n)}
    edges = defaultdict(Counter)
    for pos, op, name, val in S.decode(d.code):
        if op in (0x00, 0x01, 0x02) and val in tops:
            edges[tops[val]][d.owner(pos)] += 1
    inv = {v: k for k, v in tops.items()}
    for tgt in sorted(edges, key=lambda t: inv[t]):
        print(f"  {tgt:8} <- " + ", ".join(f"{k}" for k, _v in edges[tgt].most_common()))

    print("\n== speakers per block ==")
    for g, idx in order:
        vs = Counter(re.match(r"(v_[a-z]+)", d.voices[i]).group(1) if d.voices[i] else "-"
                     for i in idx)
        print(f"  {g:8} " + " ".join(f"{k}:{v}" for k, v in vs.most_common(8)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
