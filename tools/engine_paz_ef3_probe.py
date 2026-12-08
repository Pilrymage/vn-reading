#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe every ef_fd archive with the candidate keys taken from the unpacked exe.

usage:  python tools/engine_paz_ef3.py probe
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from engine_paz import Blowfish  # noqa: E402
from engine_paz_ef3 import IMG, archives, hdr  # noqa: E402


def swap8(pt: bytes) -> bytes:
    return b"".join(pt[i:i + 4][::-1] + pt[i + 4:i + 8][::-1] for i in range(0, len(pt), 8))


def probe() -> int:
    img = IMG.read_bytes()
    keys = []
    for slot in range(12):
        base = 0xBB150 + slot * 32
        k = img[base:base + 32]
        keys.append(("slot%d" % slot, k))
    for p in archives():
        raw = p.read_bytes()
        sk, tag, tl, _ = hdr(p)
        toc = bytes(b ^ sk for b in raw[0x24:0x24 + (tl & ~7 if 0 < tl < 0x100000 else 0x40)])
        if len(toc) < 8:
            print("%-14s toc_len 0x%x too small/sketchy" % (p.name, tl))
            continue
        hits = []
        for knm, k in keys:
            bf = Blowfish(k)
            for cnm, ct in (("id", toc), ("sw", swap8(toc))):
                pt = bf.decrypt(ct[:len(toc) - len(toc) % 8])
                cnt = struct.unpack_from("<I", pt, 0)[0]
                if 0 < cnt < 0x20000:
                    hits.append((knm, cnm, cnt, pt[:24]))
        print("%-14s sk=0x%02x toc_len=0x%-6x hits=%s" %
              (p.name, sk, tl, hits if hits else "-"))
    return 0


if __name__ == "__main__":
    raise SystemExit(probe())
