#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Read-only probe #7: read the call sequence + jump structure out of amain/main.

The BGI builds here push a `03 00 00 00 <u32 abs addr>` string reference before
the call opcode, so a linear scan gives the order of calls; the words between
two references are the opcodes/jump arguments, which is where the route branch
condition lives.
"""
from __future__ import annotations

import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import engine_arc_dsc as D  # noqa: E402
import engine_arc_bgi_text as T  # noqa: E402
from engine_arc_bgi import read_bgi  # noqa: E402
from extract_arc_bgi import GAME  # noqa: E402

ARC = GAME / "data01000.arc"
PUSH = re.compile(rb"\x03\x00\x00\x00")


def one(tab: dict[str, bytes], name: str) -> None:
    d = D.decompress(tab[name])
    print(f"===== {name}  {len(d)} bytes")
    print("  head:", d[:40].hex(" "))
    # every NUL-terminated printable run and its offset
    strs = {}
    for m in re.finditer(rb"[\x20-\x7e]{2,}", d):
        s = m.group().decode("ascii", "ignore")
        if re.fullmatch(r"[a-z]{0,4}\d{3,4}|[a-z]{2,}|[A-Za-z0-9_.]+", s):
            strs[m.start()] = s
    # walk the bytecode as u16 words, flagging push-string references
    i = 0x10
    seq = []
    while i + 8 <= len(d):
        if d[i:i + 4] == b"\x03\x00\x00\x00":
            addr = struct.unpack_from("<I", d, i + 4)[0]
            seq.append((i, addr, strs.get(addr, f"?{addr:#x}")))
            i += 8
            continue
        i += 2
    for off, addr, s in seq:
        gap = d[off:off + 4].hex()
        print(f"  @{off:#06x} push-> {s:14} (addr {addr:#06x})")
    print(f"  ... {len(seq)} pushes")


def main() -> None:
    tab = read_bgi(ARC)
    for n in (sys.argv[1:] or ["amain", "bmain", "cmain", "dmain", "main"]):
        one(tab, n)


if __name__ == "__main__":
    main()
