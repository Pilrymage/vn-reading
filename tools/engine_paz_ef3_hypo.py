#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Cheap hypothesis battery for the ef_fd PAZ TOC (no emulation).

usage:  python tools/engine_paz_ef3_hypo.py
"""
from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from engine_paz import Blowfish, unobfuscate3  # noqa: E402
from engine_paz_ef3 import IMG, archives  # noqa: E402

PAZ = None


def rc4(key: bytes, data: bytes) -> bytes:
    s = list(range(256))
    j = 0
    for i in range(256):
        j = (j + s[i] + key[i % len(key)]) & 0xFF
        s[i], s[j] = s[j], s[i]
    i = j = 0
    out = bytearray()
    for b in data:
        i = (i + 1) & 0xFF
        j = (j + s[i]) & 0xFF
        s[i], s[j] = s[j], s[i]
        out.append(b ^ s[(s[i] + s[j]) & 0xFF])
    return bytes(out)


def bf_encrypt(key: bytes, data: bytes) -> bytes:
    """Blowfish *encipher* (game's decryptBuf may be the inverse of what we assume)."""
    bf = Blowfish(key)
    out = bytearray(data)
    for off in range(0, len(data) - len(data) % 8, 8):
        xl, xr = struct.unpack_from("<II", data, off)
        xl, xr = bf._encipher(xl, xr)
        struct.pack_into("<II", out, off, xl, xr)
    return bytes(out)


def score(pt: bytes) -> tuple[int, int]:
    cnt = struct.unpack_from("<I", pt, 0)[0]
    ok = 100 if 0 < cnt < 0x20000 else 0
    printable = sum(1 for c in pt[:128] if 32 <= c < 127 or c == 0)
    return ok + printable // 4, cnt


def main() -> int:
    paz = next(p for p in archives() if p.name == "scr_sc.paz")
    raw = paz.read_bytes()
    sk = raw[0x23]
    toc = bytes(b ^ sk for b in raw[0x24:0x24 + 0x198])
    img = IMG.read_bytes()
    k0 = img[0xBB150:0xBB150 + 32]
    k1 = img[0xBB290:0xBB290 + 32]
    tests: list[tuple[str, bytes]] = []
    for knm, k in (("k0", k0), ("k1", k1)):
        tests.append(("RC4 %s" % knm, rc4(k, toc)))
        tests.append(("XOR %s" % knm, bytes(a ^ k[i % 32] for i, a in enumerate(toc))))
        tests.append(("BFdec %s" % knm, Blowfish(k).decrypt(toc)))
        tests.append(("BFenc %s" % knm, bf_encrypt(k, toc)))
        tests.append(("BFdec %s rev-in" % knm,
                      b"".join(Blowfish(k).decrypt(toc)[i:i + 4][::-1] + Blowfish(k).decrypt(toc)[i + 4:i + 8][::-1]
                               for i in range(0, len(toc), 8))))
    for ver in (1, 2):
        tests.append(("unobf3 v%d scr_sc.paz" % ver, bytes(unobfuscate3("scr_sc.paz", bytearray(toc), ver))))
        tests.append(("unobf3 v%d scr_sc" % ver, bytes(unobfuscate3("scr_sc", bytearray(toc), ver))))
    tests.append(("raw toc", toc))
    tests.append(("zlib deflate toc", bytes(toc)))
    res = []
    for name, pt in tests:
        s, cnt = score(pt)
        res.append((s, name, cnt, pt[:32]))
    res.sort(reverse=True)
    for s, name, cnt, head in res:
        print("score=%3d %-22s cnt=%08x %r" % (s, name, cnt, head))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
