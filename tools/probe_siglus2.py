#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Second probe: where does the table end and what is a payload made of?

The header of Siglus `Scene.pck` opens with a `(u32, u32)` pair of equal counts,
then a run of 8-byte records whose first word repeats in groups of three
(0x2f7 x3, 0x112 x3, 0xb7 x4) — that repetition is the thing to explain, so this
probe walks the whole word array looking for the boundary where offsets resume
increasing, then dumps and tries zlib at the first few candidate payloads.
"""
from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

TARGETS = [
    r"F:\Galgame\_extract\087-Angel Beats! First Beat\Angel Beats! -1st beat- v1.03\Scene.chs",
    r"F:\Galgame\_extract\091-Summer Pockets\Summer Pockets\SceneZH.pck",
]


def u32(b: bytes, off: int) -> int:
    return struct.unpack_from("<I", b, off)[0]


def dump_at(b: bytes, off: int, n: int = 48) -> str:
    return " ".join(f"{x:02x}" for x in b[off:off + n])


def try_zlib(b: bytes, off: int) -> str:
    for wbits in (15, -15, 31):
        try:
            d = zlib.decompressobj(wbits)
            out = d.decompress(b[off:off + 200000], 4096)
            if out:
                return f"zlib(wbits={wbits}) -> {len(out)}B head={out[:32]!r}"
        except Exception as exc:  # noqa: BLE001
            last = type(exc).__name__
            _ = last
    return "no zlib"


def probe(path: str) -> None:
    b = Path(path).read_bytes()
    print(f"\n=== {Path(path).name}  {len(b)} bytes ===")

    words = [u32(b, i * 4) for i in range(min(len(b) // 4, 400))]
    print("words[0:120]:")
    for row in range(0, 120, 10):
        print("  ", " ".join(f"{w:#x}" for w in words[row:row + 10]))

    # candidate payload offsets: any u32 that is 8 < v < len(b) appearing in the
    # first 200 words; report which are strictly increasing (a real offset table)
    cands = [w for w in words[:200] if 0x800 < w < len(b)]
    inc, run = [], []
    for v in cands:
        if run and v > run[-1]:
            run.append(v)
        else:
            if len(run) >= 4:
                inc.append(run[:])
            run = [v]
    if len(run) >= 4:
        inc.append(run)
    print(f"increasing runs (>=4): {[[hex(x) for x in r[:6]] + (['...'] if len(r) > 6 else []) for r in inc]}")

    for off in sorted({r[0] for r in inc})[:4]:
        print(f"  payload @ {off:#x}: {dump_at(b, off)}  | {try_zlib(b, off)}")


if __name__ == "__main__":
    for t in sys.argv[1:] or TARGETS:
        probe(t)
