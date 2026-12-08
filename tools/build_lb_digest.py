#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Scene digest for 078-Little Busters! EX.

For every one of the 127 scene blocks that carries text, print:
  scene number · block bytes · records · chars
  the date banner (`0x04:0x0000`)
  CG / background prefix tally (CGKM->小毬, CGHR->葉留佳 ...)
  first two and last two lines of actual body text

The last column is what lets a human assign a block to a route without guessing:
the text itself says 「鈴」 or 「佐々美」 far more reliably than a scene number.
"""
from __future__ import annotations

import collections
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_lb_graph as G  # noqa: E402
from engine_reallive import ScenarioParser, decode_with  # noqa: E402

CG = re.compile(rb"\b(CG|FC|FG)([A-Z]{2})[0-9]")
SPEAKER = re.compile(r"^【([^】]{1,24})】\s*(.*)$", re.S)


def clean(text: str) -> str:
    if "\ufffd" in text:
        text = text.replace("\ufffd", "")
    if not text:
        return ""
    n = len(text)
    cjk = sum(1 for c in text if "\u4e00" <= c <= "\u9fff" or "\u3040" <= c <= "\u30ff")
    ctrl = sum(1 for c in text if ord(c) < 0x20 or 0xE000 <= ord(c) <= 0xF8FF)
    if cjk / n < 0.15 or ctrl:
        return ""
    return text


def scene_lines(body: bytes) -> list[str]:
    out = []
    for raw in ScenarioParser(body).parse():
        t = decode_with(raw, "cp932").strip().strip('"')
        if not t:
            continue
        t = clean(t)
        if not t:
            continue
        m = SPEAKER.match(t)
        if m and m.group(2).strip():
            out.append(f"{m.group(1)}「{m.group(2).strip()}」")
        else:
            out.append(t.replace("「", "").replace("」", "").strip() if m else t.strip())
    return [x for x in out if x]


def main() -> int:
    data = G.SEEN.read_bytes()
    blocks = {i: (o, l) for i, o, l in G.toc(data)}
    w = G.walk_all()
    for idx in sorted(w):
        o, l = blocks[idx]
        body = G._apply_xor2(G._scenario_body(data[o:o + l])[0], G.SECOND_XOR["LBEX"])
        lines = scene_lines(body)
        if not lines:
            continue
        chars = sum(len(x) for x in lines)
        dates = set()
        cg = collections.Counter()
        for (m, f), raw in w[idx].args:
            if (m, f) == (0x04, 0x0000):
                for chunk in re.findall(rb'"([^"]*)"', raw):
                    try:
                        dates.add(chunk.decode("cp932"))
                    except UnicodeDecodeError:
                        pass
            for mt in CG.finditer(raw):
                cg[mt.group(2).decode()] += 1
        heads = " / ".join(lines[:2])
        tails = " / ".join(lines[-2:])
        print(f"### {idx}  bytes={l} lines={len(lines)} chars={chars}")
        if dates:
            print(f"    date: {' | '.join(sorted(dates))}")
        if cg:
            print(f"    cg: {' '.join(f'{k}:{v}' for k, v in cg.most_common(6))}")
        print(f"    head: {heads[:180]}")
        print(f"    tail: {tails[:180]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
