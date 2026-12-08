#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Fourth battery: byte-order / XOR derivations of the 0xbb150 block as TOC key.

usage:  python tools/engine_paz_ef3_hypo4.py
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from engine_paz import Blowfish  # noqa: E402
from engine_paz_ef3 import IMG, archives  # noqa: E402


def score(pt: bytes) -> tuple[int, int]:
    cnt = struct.unpack_from("<I", pt, 0)[0]
    ok = 100 if 0 < cnt < 0x20000 else 0
    printable = sum(1 for c in pt[:160] if 32 <= c < 127 or c == 0)
    return ok + printable // 4, cnt


def rev8(b: bytes, n: int) -> bytes:
    return b"".join(b[i:i + n][::-1] for i in range(0, len(b), n))


def main() -> int:
    paz = next(p for p in archives() if p.name == "scr_sc.paz")
    raw = paz.read_bytes()
    sk = raw[0x23]
    toc = bytes(b ^ sk for b in raw[0x24:0x24 + 0x198])
    img = IMG.read_bytes()
    k0 = img[0xBB150:0xBB150 + 32]
    k1 = img[0xBB290:0xBB290 + 32]
    cands: list[tuple[str, bytes]] = [
        ("k0^0xaa", bytes(b ^ 0xAA for b in k0)),
        ("k0^k1", bytes(a ^ b for a, b in zip(k0, k1))),
        ("k0+k1", k0 + k1),
        ("k1+k0", k1 + k0),
        ("k0 rev8", rev8(k0, 8)),
        ("k0 rev16", rev8(k0, 16)),
        ("k0 rev32", k0[::-1]),
        ("k0 u64rev", rev8(k0, 4)),
        ("k0[0:16]*2", k0[:16] * 2),
        ("k0[16:]*2", k0[16:] * 2),
        ("k1^0xaa", bytes(b ^ 0xAA for b in k1)),
        ("k1 rev8", rev8(k1, 8)),
        ("k1 u64rev", rev8(k1, 4)),
        ("k1+k0rev", k1 + k0[::-1]),
    ]
    res = []
    for nm, key in cands:
        for cnm, ct in (("id", toc), ("sw", b"".join(toc[i:i + 4][::-1] + toc[i + 4:i + 8][::-1]
                                                     for i in range(0, len(toc), 8)))):
            pt = Blowfish(key).decrypt(ct)
            s, cnt = score(pt)
            res.append((s, nm, cnm, cnt, pt[:24]))
    res.sort(reverse=True)
    for s, nm, cnm, cnt, head in res[:8]:
        print("score=%3d %-12s %-2s cnt=%08x %r" % (s, nm, cnm, cnt, head))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
