#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Stage 4: byte-exact view of a payload window so the record layout can be
read off without guessing.  Each line: offset, 16 raw bytes, then either a
cp950 decode of the run or a hex-only control line.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

RIO = Path(r"F:\Galgame\_extract\106-Yume Miru Kusuri\梦见之药\rio.arc")


def rotr(b: bytes, n: int = 2) -> bytes:
    return bytes((((x >> n) | (x << (8 - n))) & 0xFF) for x in b)


def read_index(data: bytes):
    count = struct.unpack_from("<I", data, 8)[0]
    idx = struct.unpack_from("<I", data, 12)[0]
    out = {}
    for i in range(count):
        b = idx + i * 17
        name = data[b:b + 9].split(b"\0")[0].decode("ascii", "replace")
        size, off = struct.unpack_from("<II", data, b + 9)
        out[name] = (size, off)
    return out


def main() -> None:
    data = RIO.read_bytes()
    entries = read_index(data)
    want = sys.argv[1]
    a = int(sys.argv[2], 0)
    b = int(sys.argv[3], 0)
    size, off = entries[want]
    blob = rotr(data[off:off + size], 2)
    b = min(b, len(blob))
    i = a
    while i < b:
        row = blob[i:i + 16]
        hexs = " ".join(f"{x:02x}" for x in row)
        asci = "".join(chr(x) if 0x20 <= x < 0x7F else "." for x in row)
        print(f"{i:#06x}  {hexs:<48} {asci}")
        i += 16
    print()
    # annotated run walk covering the same window
    i = a
    while i < b:
        j = i
        while j < len(blob) and blob[j] != 0:
            j += 1
        run = blob[i:j]
        if run:
            try:
                t = run.decode("cp950")
                tag = "text"
            except UnicodeDecodeError:
                t = run.decode("cp950", "replace")
                tag = "mixed"
            print(f"  {i:#06x} [{tag:<5}] len={len(run):<3} {run.hex(' ')[:60]:<60} {t[:40]!r}")
        i = j + 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
