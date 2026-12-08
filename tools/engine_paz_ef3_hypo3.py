#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Third battery: the 8-char codes the exe keeps RC4-encrypted, as PAZ keys.

The exe's string table (RC4'd with "ef_fd.chm") decrypts to
    InstallKeyCode / SerialCode / SOFTWARE\\minori\\ef_fd / kernel32.dll /
    GetLocalTime / 31t2Edk4 / G4YS36o7 / umTkCwX7 / 97Hy2gfd
so those codes are the only *plausible* key-looking material outside the
0x140-byte block.

usage:  python tools/engine_paz_ef3_hypo3.py
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from engine_paz import Blowfish  # noqa: E402
from engine_paz_ef3 import IMG, archives  # noqa: E402
from engine_paz_ef3_hypo import rc4  # noqa: E402

CODES = [b"31t2Edk4", b"G4YS36o7", b"umTkCwX7", b"97Hy2gfd",
         b"SOFTWARE\\minori\\ef_fd", b"kernel32.dll", b"GetLocalTime"]


def score(pt: bytes) -> tuple[int, int]:
    cnt = struct.unpack_from("<I", pt, 0)[0]
    ok = 100 if 0 < cnt < 0x20000 else 0
    printable = sum(1 for c in pt[:160] if 32 <= c < 127 or c == 0)
    return ok + printable // 4, cnt


def main() -> int:
    paz = next(p for p in archives() if p.name == "scr_sc.paz")
    raw = paz.read_bytes()
    sk = raw[0x23]
    toc = bytes(b ^ sk for b in raw[0x24:0x24 + 0x198])
    img = IMG.read_bytes()
    blk = img[0xBB150:0xBB290]
    res = []
    for c in CODES:
        res.append((c, "bf key", Blowfish(c).decrypt(toc)))
        res.append((c, "rc4 toc", rc4(c, toc)))
        for ln in (32, 40, 48, 56):
            k = rc4(c, blk[:ln])
            res.append((c, "bf rc4(%d)" % ln, Blowfish(k).decrypt(toc)))
            k2 = rc4(c, img[0xBB290:0xBB290 + ln])
            res.append((c, "bf rc4d(%d)" % ln, Blowfish(k2).decrypt(toc)))
    for c, nm, pt in sorted(res, key=lambda x: -score(x[2])[0])[:8]:
        s, cnt = score(pt)
        print("score=%3d %-12s %-12s cnt=%08x %r" % (s, c.decode(), nm, cnt, pt[:24]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
