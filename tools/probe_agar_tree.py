#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""428 AGAR WAD: full reader.

The archive has two layers, which is why a single flat entry table never parsed:

1. **Name tree** starting at `0x1550f`-ish (right after the flat name list).
   `u32 child_count` then per child `u8 is_dir | u32 name_len | name`, recursing
   into directories. This yields every full path.

2. **Entry table** after the tree: one fixed-size record per file, in tree
   order, holding offset and size.

The flat list near the header (`u32 len + name` repeated `count` times) is just
a name index for fast lookup; it carries no offsets at all, which is why trying
to read integers out of it produced impossible sizes.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

BASE = Path(r"F:\Galgame\_extract\050-428 Shibuya Scramble\428_shibuya_scramble_en")
OLD = BASE / "shibuya_desktop_data_core.wad.OrigBAK"


class Cur:
    def __init__(self, blob: bytes, pos: int) -> None:
        self.b = blob
        self.p = pos

    def u32(self) -> int:
        v = struct.unpack_from("<I", self.b, self.p)[0]
        self.p += 4
        return v

    def u8(self) -> int:
        v = self.b[self.p]
        self.p += 1
        return v

    def raw(self, n: int) -> bytes:
        v = self.b[self.p : self.p + n]
        self.p += n
        return v


def walk_tree(c: Cur, prefix: str, out: list[str], depth: int = 0) -> None:
    n = c.u32()
    if n > 10000:
        raise ValueError(f"child count {n} at {c.p - 4:#x} (depth {depth})")
    for _ in range(n):
        is_dir = c.u8()
        ln = c.u32()
        name = c.raw(ln).decode("ascii", "replace")
        path = f"{prefix}/{name}" if prefix else name
        if is_dir == 1:
            walk_tree(c, path, out, depth + 1)
        else:
            out.append(path)


def main() -> int:
    p = OLD
    with p.open("rb") as f:
        blob = f.read()
    count = struct.unpack_from("<I", blob, 0x10)[0]
    print(f"count={count} size={len(blob):,}")

    # the tree begins right after the flat name list; find it by trying every
    # plausible start and keeping the one that yields exactly `count` files
    best = None
    for start in range(0x14000, 0x17000):
        n = struct.unpack_from("<I", blob, start)[0]
        if not (1 <= n <= 16):
            continue
        try:
            files: list[str] = []
            c = Cur(blob, start)
            walk_tree(c, "", files)
        except (ValueError, IndexError, UnicodeDecodeError):
            continue
        if len(files) == count:
            best = (start, c.p, files)
            break
    if not best:
        print("tree not located")
        return 1
    start, end, files = best
    print(f"tree @ {start:#x}..{end:#x}  files={len(files)}")
    for f in files[:6]:
        print("   ", f)
    for f in files:
        if "sns" in f:
            print("   SCRIPT", f)
    print(f"entry table would start at {end:#x}; remaining {len(blob) - end:,} bytes")
    print("next 48 bytes:", blob[end : end + 48].hex(" "))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
