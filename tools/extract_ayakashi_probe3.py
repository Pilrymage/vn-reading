#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""061 Ayakasi.exe: locate the code that touches the "WARC 1.7" magic.

Prints PE sections, then every x86 instruction-encoding candidate that
references the string's virtual address (push/mov/mov-eax/lea ...).
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

EXE = Path(r"F:\Galgame\_extract\061-Ayakashibito\Future-h\Ayakasi.exe")
OUT = Path(r"D:\github\vn-reading\tools\_aya_xref.txt")


def sections(raw: bytes):
    e = struct.unpack_from("<I", raw, 0x3C)[0]
    nsec = struct.unpack_from("<H", raw, e + 6)[0]
    optsz = struct.unpack_from("<H", raw, e + 20)[0]
    base = struct.unpack_from("<I", raw, e + 24 + 28)[0]   # ImageBase
    tbl = e + 24 + optsz
    for i in range(nsec):
        o = tbl + i * 40
        name = raw[o:o + 8].rstrip(b"\0").decode("latin-1")
        vsize, vaddr, rsize, raddr = struct.unpack_from("<IIII", raw, o + 8)
        yield name, vaddr, vsize, raddr, rsize, base


def main() -> None:
    raw = EXE.read_bytes()
    lines = []
    say = lines.append
    secs = list(sections(raw))
    for name, va, vs, ra, rs, base in secs:
        say(f"{name:9s} va={va:#010x} vs={vs:>9} ra={ra:#010x} rs={rs:>9}")

    def off2va(off: int) -> int | None:
        for name, va, vs, ra, rs, base in secs:
            if ra <= off < ra + rs:
                return base + va + (off - ra)
        return None

    def va2off(v: int) -> int | None:
        for name, va, vs, ra, rs, base in secs:
            if base + va <= v < base + va + max(vs, rs):
                return ra + (v - base - va)
        return None

    magic_off = raw.find(b"WARC 1.7")
    magic_va = off2va(magic_off)
    say(f"\n'WARC 1.7' file_off={magic_off:#x} va={magic_va:#x}")

    # every 4-byte little endian occurrence of that VA
    pat = struct.pack("<I", magic_va)
    hits = []
    i = raw.find(pat)
    while i != -1:
        hits.append(i)
        i = raw.find(pat, i + 1)
    say(f"\nVA referenced {len(hits)} times")
    for h in hits:
        lo = max(0, h - 8)
        say(f"  @{h:#08x}  ctx: {raw[lo:h+8].hex(' ')}")

    # also: which strings sit near the magic (format hints)
    say("\n--- strings within +-0x400 of the magic ---")
    win = raw[max(0, magic_off - 0x400):magic_off + 0x400]
    import re
    for m in re.finditer(rb"[\x20-\x7e]{5,}", win):
        say(f"   {m.group().decode('ascii')}")

    OUT.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
