#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Third probe: get the real geometry of Siglus `Scene.pck` / `Scene.chs`.

Questions this answers with bytes instead of guesses:
  1. How long is the record table (are `(a,b)` pairs really 8 bytes each, and
     where does the monotonically-increasing offset run stop for good)?
  2. Where does UTF-16LE CJK text live (density map), so we know if the payload
     is a plain text pool or something compressed.
  3. What do the first few payloads look like as u32 arrays.
"""
from __future__ import annotations

import re
import struct
import sys
from pathlib import Path

TARGETS = [
    r"F:\Galgame\_extract\087-Angel Beats! First Beat\Angel Beats! -1st beat- v1.03\Scene.chs",
    r"F:\Galgame\_extract\091-Summer Pockets\Summer Pockets\SceneZH.pck",
]

CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uff01-\uff60]")


def u32(b: bytes, off: int) -> int:
    return struct.unpack_from("<I", b, off)[0]


def hexdump(b: bytes, off: int, n: int, base: int = 0) -> str:
    out = []
    for i in range(0, n, 16):
        row = b[off + i:off + i + 16]
        if not row:
            break
        hx = " ".join(f"{x:02x}" for x in row)
        asc = "".join(chr(x) if 32 <= x < 127 else "." for x in row)
        out.append(f"  {base + off + i:08x}  {hx:<47}  {asc}")
    return "\n".join(out)


def probe(path: str) -> None:
    b = Path(path).read_bytes()
    print(f"\n{'=' * 70}\n=== {Path(path).name}  {len(b):,} bytes ===")
    print("head 0x00..0x60:")
    print(hexdump(b, 0, 0x60))

    # ---- 1. record table geometry: 8-byte records starting at 8
    print("\n-- 8-byte records from 8 --")
    prev = -1
    for i in range(40):
        a, c = u32(b, 8 + i * 8), u32(b, 8 + i * 8 + 4)
        flag = ""
        if prev >= 0 and c < prev:
            flag = "  <== offset DECREASES"
        if 0 < c < len(b):
            prev = c
        print(f"  [{i:3d}] @0x{8 + i * 8:04x}  a=0x{a:x} ({a})  b=0x{c:x} ({c}){flag}")

    # ---- 2. UTF-16LE CJK density map (4 KiB buckets)
    print("\n-- UTF-16LE CJK density (4 KiB buckets, aligned even) --")
    dec = b.decode("utf-16le", "replace")
    bucket = 4096
    rows = []
    for start in range(0, len(b) - 4095, bucket):
        seg = b[start:start + bucket]
        s = seg.decode("utf-16le", "replace")
        n_cjk = len(CJK.findall(s))
        n_fffd = s.count("\ufffd")
        rows.append((start, n_cjk, n_fffd))
    hot = [r for r in rows if r[1] > 100]
    print(f"  buckets={len(rows)}  hot(>100 CJK)={len(hot)}  totalCJK={sum(r[1] for r in rows)}"
          f"  totalFFFD={sum(r[2] for r in rows)}")
    for start, n, f in hot[:30]:
        print(f"    {start:#08x} cjk={n:5d} fffd={f}")

    # ---- 3. first payloads as u32 arrays
    print("\n-- first payload candidates as u32 --")
    for off in (u32(b, 12), u32(b, 0x1814) if len(b) > 0x1820 else 0):
        if not (0 < off < len(b)):
            continue
        ws = [u32(b, off + i * 4) for i in range(24)]
        print(f"  @{off:#x}: {[w for w in ws]}")
        print(f"  @{off:#x} hex:\n{hexdump(b, off, 0x60)}")


if __name__ == "__main__":
    for t in sys.argv[1:] or TARGETS:
        probe(t)
