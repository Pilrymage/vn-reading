#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""YU-RIS `.ypf` (Maggot Baits / Euphoria 系) — index reader.

Header observed on 17 real archives:

    59 50 46 00 | ea 01 00 00 | 90 08 00 00 | 53 b0 01 00
    'YPF\\0'     490           2192          110675

`file_count` matches the number of visible names, so the first two u32 are
settled. The third is either the index size or its offset; dumping the region
decides it, since an index made of length-prefixed names is self-verifying:
each record must chain exactly onto the next one.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path


def dump(path: Path, at: int, n: int = 128) -> None:
    with path.open("rb") as f:
        f.seek(at)
        blob = f.read(n)
    for i in range(0, len(blob), 16):
        chunk = blob[i : i + 16]
        hexpart = " ".join(f"{b:02x}" for b in chunk)
        text = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        print(f"  {at + i:08x}  {hexpart:<48} {text}")


def main() -> int:
    paths = [Path(a) for a in sys.argv[1:]]
    for p in paths:
        with p.open("rb") as f:
            head = f.read(32)
        magic, count, a, b = struct.unpack("<4sIII", head[:16])
        print(f"\n=== {p.name}  {p.stat().st_size:,} bytes")
        print(f"    magic={magic!r} count={count} argA={a} (0x{a:x}) argB={b} (0x{b:x})")
        print(f"    tail of header: {head[16:32].hex()}")
        print(f"    --- at 0x{b:x} ({b}) ---")
        dump(p, b, 96)
        print(f"    --- at 0x{a:x} ({a}) ---")
        dump(p, a, 96)
        print(f"    --- right after header (0x10) ---")
        dump(p, 16, 96)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
