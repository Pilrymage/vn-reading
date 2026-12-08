#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe 093's `Script_Cn.pak`: per-`.kgo` scene-name table.

A `.kgo` (SR10) header carries `(start,size)` triples; the third starts the
display-string pool, the first holds a **scene-name table** whose records are

    u16 rec_len | u16 script_id | u32 ? | u16 ? | u32 ? | u16 ? | u16 ? |
    u32 ? | ASCII name + NUL

so every script names the scenes it implements (`a01`, `af01_1`, `t07` …).
`Scene.tbl` in the same archive lists all 228 names in table order, which is the
game's own scene ordering.
"""
from __future__ import annotations

import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine_hy_pack import HyPack  # noqa: E402

BASE = Path(r"F:\Galgame\_extract\093-Symphonic Rain\Symphonic Rain")
PAK = BASE / "Script_Cn.pak"
NAME = re.compile(rb"[a-z][a-z0-9_]{1,14}\x00")


def scenes_of(data: bytes) -> list[str]:
    u = struct.unpack_from("<16I", data, 0)
    start, size = u[7], u[8]
    if not (0x40 <= start <= len(data) and size and start + size <= len(data)):
        return []
    blob = data[start:start + size]
    out = []
    for m in NAME.finditer(blob):
        s = m.group()[:-1].decode("latin-1")
        if s not in out:
            out.append(s)
    return out


def main() -> None:
    pak = HyPack(PAK)
    rows = []
    for e in pak.entries:
        if not e.name.lower().endswith(".kgo"):
            continue
        num = re.sub(r"\D", "", e.name) or "0"
        d = pak.read(e)
        u = struct.unpack_from("<16I", d, 0)
        rows.append((int(num), e.name, len(d), u[15], scenes_of(d)))
    rows.sort()
    for num, name, ln, nstr, sc in rows:
        print(f"{name}  {ln:>7}B pool={nstr:>4}  {', '.join(sc) if sc else '-'}")
    print(f"\n{len(rows)} scripts")


if __name__ == "__main__":
    main()
