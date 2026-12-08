#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Second hypothesis battery: string keys, header tag key, unaligned slices.

usage:  python tools/engine_paz_ef3_hypo2.py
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


def main() -> int:
    paz = next(p for p in archives() if p.name == "scr_sc.paz")
    raw = paz.read_bytes()
    sk = raw[0x23]
    hdr = bytes(b ^ sk for b in raw[:0x24])
    toc = bytes(b ^ sk for b in raw[0x24:0x24 + 0x198])
    img = IMG.read_bytes()
    cands: list[tuple[str, bytes]] = []
    for s in (b"ef_fd.chm", b"ef_fd", b"ef_fd_cn", b"ef_fd.chm\x00", b"minori",
              b"SOFTWARE\\minori\\ef_fd", b"SerialCode", b"scr_sc.paz", b"scr",
              b"names.txt", b"system.dat", b"ef_fd.exe", b"ef_fd_cn.exe",
              b"31t2Edk4", b"G4YS36o7", b"umTkCwX7", b"97Hy2gfd"):
        cands.append(("str %r" % s, s))
    cands.append(("tag32", hdr[:32]))
    cands.append(("tag16", hdr[:16]))
    for start in (0xBB150, 0xBB290):
        for off in range(0, 16, 4):
            for ln in (32, 40, 48, 56):
                cands.append(("blk %x+%d/%d" % (start, off, ln),
                              img[start + off:start + off + ln]))
    res = []
    for name, key in cands:
        if len(key) < 4:
            continue
        pt = Blowfish(key).decrypt(toc)
        s, cnt = score(pt)
        res.append((s, name, cnt, len(key), pt[:24]))
    res.sort(reverse=True)
    for s, name, cnt, ln, head in res[:10]:
        print("score=%3d %-28s len=%2d cnt=%08x %r" % (s, name, ln, cnt, head))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
