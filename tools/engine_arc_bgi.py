#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Kira Kira (BGI / Ethornell) `PackFile` archive reader.

Index (verified against 080-Kira Kira, 2026-11-29):

    +0   char magic[12]  "PackFile    "
    +12  u32  count
    +16  entry[count], stride 32:
             char name[16]
             u32  offset          (relative to payload base = 16 + 32*count)
             u32  size
             u32  reserved
             u32  reserved

The earlier 24-byte reading (`name[16] + u32 + u32`) mis-parses because the
record is padded to 32 bytes; with stride 24 the second entry lands inside the
first entry's reserved fields, which is why names came out as `\\x07-`.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

MAGIC = b"PackFile    "
STRIDE = 32


def read_bgi(path: str | Path) -> dict[str, bytes]:
    d = Path(path).read_bytes()
    if d[:12] != MAGIC:
        return {}
    n = struct.unpack_from("<I", d, 12)[0]
    base = 16 + n * STRIDE
    out: dict[str, bytes] = {}
    if base > len(d):
        return {}
    for i in range(n):
        o = 16 + i * STRIDE
        name = d[o:o + 16].split(b"\0")[0].decode("cp932", "replace").strip()
        off, size = struct.unpack_from("<II", d, o + 16)
        if not name or size == 0 or base + off + size > len(d):
            continue
        out[name] = d[base + off:base + off + size]
    return out


def main() -> None:
    for a in sys.argv[1:]:
        p = Path(a)
        tab = read_bgi(p)
        print(f"=== {p.name}: {len(tab)} files")
        if not tab:
            continue
        ext = {}
        for n in tab:
            e = n.rsplit(".", 1)[-1].lower() if "." in n else "?"
            ext[e] = ext.get(e, 0) + 1
        print("   ext:", sorted(ext.items(), key=lambda kv: -kv[1]))
        print("   names:", list(tab)[:12])
        for n in list(tab)[:6]:
            b = tab[n]
            print(f"   -- {n} {len(b)}B {b[:32].hex(' ')} |{b[:24].decode('cp932', 'replace')!r}|")


if __name__ == "__main__":
    main()
