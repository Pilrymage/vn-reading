#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Locate how BGI scenario bytecode carries a speaker name.

Read-only probe.  For one script it dumps the u32 instruction words around a
`show message` (0x140) so the opcode that *sets the name* can be identified by
position instead of guessed.  Prints, per candidate opcode, how often it is
followed by a short string reference, which is what a name-setter looks like.
"""
from __future__ import annotations

import os
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import engine_arc_dsc as D  # noqa: E402
import engine_arc_bgi_text as T  # noqa: E402
from engine_arc_bgi import read_bgi  # noqa: E402

CACHE = Path(os.environ.get("TEMP", r"C:\Windows\Temp")) / "arcwork"


def script(name: str) -> bytes:
    return D.decompress(read_bgi(CACHE / "080__data01000.arc")[name])


def words(d: bytes, lo: int, hi: int) -> None:
    i = lo - (lo % 4)
    while i < hi:
        w = struct.unpack_from("<I", d, i)[0]
        print(f"   {i:06x}: {w:10d} 0x{w:08x}  {d[i:i + 8].hex(' ')}")
        i += 4


def main() -> None:
    name = sys.argv[1] if len(sys.argv) > 1 else "2010"
    d = script(name)
    tbl = T.table_offset(d)
    strings = T.split_table(d, tbl)
    print(f"{name} {len(d)}B table=0x{tbl:x} strings={len(strings)}")
    # first few message opcodes and what precedes them
    hits = [i for i in range(D.header_size(d), tbl, 4)
            if struct.unpack_from("<I", d, i)[0] == 0x140][:3]
    print("   first message opcodes at:", [hex(h) for h in hits])
    for h in hits[:2]:
        print(f"  --- context before 0x{h:x}")
        words(d, h - 40, h + 8)
    # opcode histogram over u32 words (upper byte must be 0 for real opcodes)
    hist = {}
    i = D.header_size(d)
    while i + 4 <= tbl:
        w = struct.unpack_from("<I", d, i)[0]
        if w < 0x10000:
            hist[w] = hist.get(w, 0) + 1
        i += 4
    print("   u32-word hist top:", sorted(hist.items(), key=lambda kv: -kv[1])[:12])


if __name__ == "__main__":
    main()
