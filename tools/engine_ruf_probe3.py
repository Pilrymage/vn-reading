#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Stage 3: Big5 text is confirmed.  Now reverse the *record* structure so
speaker / narration / choices can be told apart before handing text to emit.

Prints a windowed "structure view" of one payload: opcode bytes (hex) between
NUL-terminated runs, plus the cp950 decoding of every run, so the command
layout can be read off directly.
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
    out = []
    for i in range(count):
        b = idx + i * 17
        name = data[b:b + 9].split(b"\0")[0].decode("ascii", "replace")
        size, off = struct.unpack_from("<II", data, b + 9)
        out.append((name, size, off))
    return out


def dec(b: bytes) -> str:
    return b.decode("cp950", "replace")


def view(blob: bytes, start: int, end: int) -> None:
    print(f"--- {start:#06x}..{end:#06x} ---")
    i = start
    while i < min(end, len(blob)):
        j = i
        while j < len(blob) and blob[j] != 0:
            j += 1
        run = blob[i:j]
        if 0 < j - i <= 1:
            print(f"  {i:#06x} op {run.hex(' ')}")
        elif run:
            print(f"  {i:#06x} run({len(run):3d}) {dec(run)!r}")
        else:
            # NUL: count how many
            k = j
            while k < len(blob) and blob[k] == 0:
                k += 1
            print(f"  {j:#06x} nul x{k - j}")
            i = k
            continue
        i = j + 1


def main() -> None:
    data = RIO.read_bytes()
    entries = dict((n, (s, o)) for n, s, o in read_index(data))
    want = sys.argv[1] if len(sys.argv) > 1 else "A002_03B"
    size, off = entries[want]
    blob = rotr(data[off:off + size], 2)
    print(f"{want} size={size} rotr2 head: {blob[:32].hex(' ')}")
    a = int(sys.argv[2], 0) if len(sys.argv) > 2 else 0x3200
    b = int(sys.argv[3], 0) if len(sys.argv) > 3 else a + 0x260
    view(blob, a, b)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
