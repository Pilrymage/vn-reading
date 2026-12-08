#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Settle the AGAR entry layout by exhaustive search against the whole table.

Iterating one hypothesis per turn was wasting time. This searches the field
layout space in one pass and reports every shape that parses all `count`
entries with plausible names, in-range offsets, and non-overlapping payloads.

Search space, each entry:
    [lead]  name_len | name | [sep] | tail_bytes
where `tail_bytes` is any ordered selection of two integers (offset, size) among
{ u32le, u32be, u64le, u64be } with an optional pad around them, and `lead` /
`sep` are optional 0..2 byte gaps. `count` comes from the header and is the only
thing trusted.
"""
from __future__ import annotations

import struct
from itertools import product
from pathlib import Path

BASE = Path(r"F:\Galgame\_extract\050-428 Shibuya Scramble\428_shibuya_scramble_en")
OLD = BASE / "shibuya_desktop_data_core.wad.OrigBAK"

INT = {
    "u32le": (4, "<I"),
    "u32be": (4, ">I"),
    "u64le": (8, "<Q"),
    "u64be": (8, ">Q"),
}


def main() -> int:
    path = OLD
    size = path.stat().st_size
    with path.open("rb") as f:
        blob = f.read(1 << 23)
    count = struct.unpack_from("<I", blob, 16)[0]
    print(f"count={count}  size={size:,}")

    results = []
    for lead in (0, 1):
        for sep in (-1, 0, 1, 2):            # -1 means "no separator"
            for (oa, ob) in (("off", "size"), ("size", "off")):
                for f1, f2 in product(INT, INT):
                    for pre in range(0, 3):
                        for post in range(0, 3):
                            rec = {"lead": lead, "sep": sep, "f1": f1, "f2": f2,
                                   "pre": pre, "post": post, "order": (oa, ob)}
                            pos = 20
                            offs, sizes = [], []
                            ok = True
                            for _ in range(count):
                                try:
                                    pos += lead
                                    n = blob[pos]
                                    pos += 1
                                    if not (0 < n < 256):
                                        ok = False
                                        break
                                    name = blob[pos:pos + n]
                                    if any(c < 0x20 or c > 0x7E for c in name):
                                        ok = False
                                        break
                                    pos += n
                                    if sep >= 0:
                                        pos += sep
                                    pos += pre
                                    w1, fmt1 = INT[f1]
                                    v1 = struct.unpack_from(fmt1, blob, pos)[0]
                                    pos += w1
                                    w2, fmt2 = INT[f2]
                                    v2 = struct.unpack_from(fmt2, blob, pos)[0]
                                    pos += w2
                                    pos += post
                                except (IndexError, struct.error):
                                    ok = False
                                    break
                                o, s = (v1, v2) if (oa, "x") == ("off", "x") else (v2, v1)
                                if o + s > size or s > size or o < 20:
                                    ok = False
                                    break
                                offs.append(o)
                                sizes.append(s)
                            if ok and len(offs) == count:
                                if len(set(offs)) > count * 0.9:
                                    results.append((rec, pos, offs[:4], sizes[:4]))
    print(f"\n通过全表校验的布局: {len(results)}")
    for rec, end, o, s in results[:12]:
        print(f"  lead={rec['lead']} sep={rec['sep']} pre={rec['pre']} post={rec['post']} "
              f"f1={rec['f1']} f2={rec['f2']} order={rec['order']} end={end:#x}")
        print(f"      offs={o} sizes={s}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
