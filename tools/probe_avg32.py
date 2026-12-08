#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe AVG32's `PACL` container (Kanon CHS: DAT\\SEEN.TXT).

Hypothesis from the first 0x60 bytes: `PACL` + 12 zero bytes + u32 count + eight
zero bytes, then `count` records of 32 bytes:

    char name[16]   "SEEN001.TXT\0\0\0\0\0"
    u32  offset
    u32  a
    u32  b
    u32  c

This walks that table, checks the geometry (`offset + a == next offset`?) and
dumps the first payload so the script format can be read off bytes.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

PATH = r"F:\Galgame\_extract\083-Kanon\KANON（汉化）\DAT\SEEN.TXT"


def main(path: str = PATH) -> None:
    b = Path(path).read_bytes()
    print(f"file {len(b)}B  magic={b[:4]!r}")
    count = struct.unpack_from("<I", b, 0x10)[0]
    print(f"count@0x10 = {count}")

    recs = []
    for k in range(count):
        off = 0x20 + k * 32
        name = b[off:off + 16].split(b"\0")[0].decode("cp932", "replace")
        o, a, bb, c = struct.unpack_from("<IIII", b, off + 16)
        recs.append((k, name, o, a, bb, c))

    print(f"{'k':>3} {'name':<14} {'offset':>9} {'a':>8} {'b':>8} {'c':>4} {'o+a':>9}")
    for r in recs[:8]:
        print(f"{r[0]:>3} {r[1]:<14} {r[2]:>9} {r[3]:>8} {r[4]:>8} {r[5]:>4} {r[2]+r[3]:>9}")
    print("  ...")
    for r in recs[-3:]:
        print(f"{r[0]:>3} {r[1]:<14} {r[2]:>9} {r[3]:>8} {r[4]:>8} {r[5]:>4} {r[2]+r[3]:>9}")

    # geometry checks
    ok_contig = sum(1 for i in range(len(recs) - 1) if recs[i][2] + recs[i][3] == recs[i + 1][2])
    print(f"contiguous (offset+a == next offset): {ok_contig}/{len(recs)-1}")
    bad = [r for r in recs if not (0 < r[2] < len(b) and 0 < r[3] <= len(b) - r[2])]
    print(f"out-of-range records: {len(bad)}")

    first = recs[0]
    o, ln = first[2], first[3]
    print(f"\nfirst payload {first[1]} @{o:#x} len={ln}")
    chunk = b[o:o + min(ln, 320)]
    print("  " + " ".join(f"{x:02x}" for x in chunk[:64]))
    for enc in ("cp932", "gbk"):
        s = "".join(c if c.isprintable() else "." for c in chunk.decode(enc, "replace"))
        print(f"  {enc:6s}| {s[:200]}")


if __name__ == "__main__":
    main(*sys.argv[1:])
