#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""040-Ourai no Gahkthun: prove the chapter structure from the `.gsc` bytecode.

Why a probe and not a guess
---------------------------
The flat book (`data/nitro_records/040-Ourai no Gahkthun.json`) is one `part`
per `.gsc` in filename order, so it says nothing about chapters.  The scripts
themselves do:

`scr.xfl` holds 129 `.gsc`; every one starts with a 36-byte header whose first
u32 is the file size, and the code section begins right after it.  Inside the
code the engine has a single "run script N" opcode, `0f 00` + u32 script id --
the very opcode `build_cannonball.py` found in 042 (`2101.gsc: 0f 00 ee 03 00
00 → 2901`).  So the call graph is readable without disassembling anything:

    1000.gsc  the master flow: 1101 1102 … 1109 [2999] 1201 … 2212
    2999.gsc  the bad-end / game-over screen (11 incoming edges, one per
              chapter block except the last)
    4001.gsc  a replay list: one scene per chapter + 2391/2392 + 4099

`1000.gsc` names **every** script 1101-2212 exactly once, in numeric order and
in chapter blocks separated by a `2999` jump.  That is the game's own chapter
table, and it is what the tree uses for its `part` boundaries.  23xx/24xx are
*not* in it -- they are the side-story block, reached from elsewhere (see
`graph()` output), which is why they are a separate part and not chapters 13+.

Usage:
    python build_gahkthun_probe.py            # chapter table + edge summary
    python build_gahkthun_probe.py --graph    # every 0f-jump edge
    python build_gahkthun_probe.py --scenes   # per-script scene lists
"""
from __future__ import annotations

import re
import struct
import sys
from collections import defaultdict
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import engine_liarsoft as E  # noqa: E402

SCR = Path(r"F:\Galgame\_extract\040-Ourai no Gahkthun\黄雷的伽克苏恩\scr.xfl")
LOOSE = Path(r"F:\Galgame\_extract\040-Ourai no Gahkthun\黄雷的伽克苏恩\scr")

JUMP = b"\x0f\x00"          # opcode 0x000f: run script <u32>


def load() -> dict[str, bytes]:
    files = E.read_xfl(SCR)
    if not files:
        raise SystemExit(f"cannot read {SCR}")
    return files


def ids_of(files: dict[str, bytes]) -> set[int]:
    return {int(k[:-4]) for k in files if k.endswith(".gsc")}


def jumps(blob: bytes, ids: set[int]) -> list[tuple[int, int]]:
    """(offset, target) for every `0f 00 <u32 id>` whose target is a real script."""
    out = []
    for m in re.finditer(re.escape(JUMP), blob):
        off = m.start() + 2
        if off + 4 > len(blob):
            continue
        tgt = struct.unpack_from("<I", blob, off)[0]
        if tgt in ids and tgt:
            out.append((m.start(), tgt))
    return out


def graph(files: dict[str, bytes]) -> dict[int, list[int]]:
    ids = ids_of(files)
    g = {}
    for name, blob in files.items():
        n = int(name[:-4])
        tgts = []
        for _off, t in jumps(blob, ids):
            if t not in tgts:
                tgts.append(t)
        g[n] = tgts
    return g


def chapter_table(files: dict[str, bytes]) -> list[list[int]]:
    """Split 1000.gsc's jump list into chapters at every `2999` jump.

    The master flow runs `1101 1102 … 1109 → 2999` (the bad-end screen) before
    the next block starts, so `2999` is the chapter terminator the engine
    itself uses.
    """
    blob = files["1000.gsc"]
    ids = ids_of(files)
    seq = [t for _off, t in jumps(blob, ids)]
    order, block = [], []
    for t in seq:
        if t == 2999:
            if block:
                order.append(block)
                block = []
            continue
        if t >= 1000:
            block.append(t)
    if block:
        order.append(block)
    return order


def scene_text(files: dict[str, bytes], num: int) -> list[str]:
    recs = E.gsc_records(files[f"{num:04d}.gsc"])
    return [r["text"] for r in recs]


def main() -> int:
    files = load()
    ids = ids_of(files)
    print(f"scr.xfl: {len(files)} 个 .gsc，编号 {min(ids)}-{max(ids)}")

    tab = chapter_table(files)
    print(f"\n1000.gsc 的分章表：{len(tab)} 章 / {sum(len(b) for b in tab)} 幕")
    for i, block in enumerate(tab, 1):
        n = len(block)
        chars = sum(len(t) for num in block for t in scene_text(files, num))
        print(f"  第 {i:2d} 章  {block[0]:04d}-{block[-1]:04d}  {n:2d} 幕  "
              f"{block[0] // 100:02d}xx  {chars:>7} 字")

    g = graph(files)
    print("\n0f-jump 边数（出度>0 的脚本）：")
    for n in sorted(g):
        if g[n]:
            print(f"  {n:04d} -> {' '.join(f'{t:04d}' for t in g[n])}")

    out = [t for n in g for t in g[n]]
    print(f"\n总边数 {len(out)}；2999 入边 {out.count(2999)}；"
          f"2311-2402 入边 {sum(1 for t in out if 2311 <= t <= 2402)}")

    if "--graph" in sys.argv:
        print("\n== 全图 ==")
        for n in sorted(g):
            print(f"{n:04d}: {g[n]}")
    if "--scenes" in sys.argv:
        print("\n== 每幕首尾 ==")
        for n in sorted(ids):
            if n < 1000:
                continue
            t = scene_text(files, n)
            if not t:
                continue
            print(f"--- {n:04d} ({len(t)} 段)")
            for s in t[:2]:
                print("    >", s[:80])
            for s in t[-1:]:
                print("    <", s[:80])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
