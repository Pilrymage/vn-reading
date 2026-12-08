#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe the SiglusEngine Scene.pck container (Key: Angel Beats / Summer Pockets).

Not an extractor yet: this prints the header as u32 words, guesses the entry
table geometry, and dumps whatever sits between the table and the first payload
so the layout can be read off real bytes instead of a blog post.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

TARGETS = [
    r"F:\Galgame\_extract\087-Angel Beats! First Beat\Angel Beats! -1st beat- v1.03\Scene.chs",
    r"F:\Galgame\_extract\091-Summer Pockets\Summer Pockets\SceneZH.pck",
]


def u32(b: bytes, off: int) -> int:
    return struct.unpack_from("<I", b, off)[0]


def probe(path: str) -> None:
    p = Path(path)
    b = p.read_bytes()
    print(f"\n=== {p.name}  {len(b)} bytes ===")
    print("first 32 words:", [hex(u32(b, i * 4)) for i in range(32)])

    n0, n1 = u32(b, 0), u32(b, 4)
    print(f"word0={n0} word1={n1}")

    # hypothesis A: u32 n, u32 m, then n entries of 8 bytes (u32 tag, u32 offset)
    for hdr in (8, 12, 16):
        cnt = (u32(b, hdr - 8), u32(b, hdr - 4))[0]
        table = [(u32(b, hdr + i * 8), u32(b, hdr + i * 8 + 4)) for i in range(6)]
        print(f"  hdr={hdr} entry8 dump: {[(hex(a), hex(c)) for a, c in table]}")

    print("bytes 0..0x50:")
    print(" ", " ".join(f"{x:02x}" for x in b[:0x50]))
    # is there a gap between a 8+n*8 table and the first payload?
    for n in (n0, n1):
        for head in (8, 12, 16):
            table_end = head + n * 8
            if table_end < len(b):
                chunk = b[table_end:table_end + 96]
                print(f"  n={n} head={head} table_end={table_end} after-table: {chunk[:64]!r}")

    # look for readable names right after the likely table
    print("printable runs in first 8 KiB:")
    runs = []
    cur = bytearray()
    for i, x in enumerate(b[:8192]):
        if 32 <= x < 127:
            cur.append(x)
        else:
            if len(cur) >= 6:
                runs.append((i - len(cur), cur.decode("ascii")))
            cur = bytearray()
    for off, s in runs[:25]:
        print(f"   {off:#06x} {s}")


if __name__ == "__main__":
    for t in sys.argv[1:] or TARGETS:
        probe(t)
