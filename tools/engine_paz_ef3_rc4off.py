#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Try the 0xbb150 key block against a *sliding* RC4("ef_fd.chm") keystream.

The exe decrypts its strings with a fresh RC4 KSA/PRGA per string, keyed by the
literal "ef_fd.chm" (rva 0xbb464, pointer at 0xbb038).  If the 0x140-byte key
block was instead XORed by one long keystream, its plaintext is the block XOR
keystream[off:off+32] for the right `off`; each candidate is then used as the
PAZ index key.

usage:  python tools/engine_paz_ef3_rc4off.py [max_off]
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from engine_paz import Blowfish  # noqa: E402
from engine_paz_ef3 import IMG, archives  # noqa: E402


def keystream(key: bytes, n: int) -> bytes:
    s = list(range(256))
    j = 0
    for i in range(256):
        j = (j + s[i] + key[i % len(key)]) & 0xFF
        s[i], s[j] = s[j], s[i]
    i = j = 0
    out = bytearray()
    for _ in range(n):
        i = (i + 1) & 0xFF
        j = (j + s[i]) & 0xFF
        s[i], s[j] = s[j], s[i]
        out.append(s[(s[i] + s[j]) & 0xFF])
    return bytes(out)


def main(argv: list[str]) -> int:
    max_off = int(argv[0]) if argv else 0x4000
    paz = next(p for p in archives() if p.name == "scr_sc.paz")
    raw = paz.read_bytes()
    sk = raw[0x23]
    toc = bytes(b ^ sk for b in raw[0x24:0x24 + 0x198])
    img = IMG.read_bytes()
    ks = keystream(b"ef_fd.chm", max_off + 0x100)
    best = (0, None)
    for base in (0xBB150, 0xBB290):
        blk = img[base:base + 32]
        for off in range(max_off):
            k = bytes(a ^ b for a, b in zip(blk, ks[off:off + 32]))
            pt = Blowfish(k).decrypt(toc[:32])
            cnt = struct.unpack_from("<I", pt, 0)[0]
            if 0 < cnt < 0x20000:
                print("HIT base=%06x off=0x%x key=%s cnt=%d %r" % (base, off, k.hex(), cnt, pt[:16]))
                return 0
    print("no hit for offsets 0..0x%x (both blocks)" % max_off)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
