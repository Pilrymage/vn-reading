#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""085-Ef round 4: probe candidate PAZ keys around the 0xbb150 key area.

Round 3 swept 0xbb150 + 32*i (i = 0..10) as the index key for every archive and
got 0/264.  But the PAZ constructor the round-3 report located at rva 0x13cd0
does

    13d23  dec edi / dec edi / je ...
    13d27  sub edi, 6 / jne ...
    13d2c  add esi, -0x20          <-- the key base *decreases* by 32
    13d3a  lea eax, [esi + 0x4bb150]

so the source of the 32-byte copy is `0x4bb150 + esi` with a **negative** esi,
i.e. the real key slots lie *below* 0xbb150, not above it.  This tool sweeps a
window of the static image as the index key and validates it against
scr_sc.paz's table of contents (tag "ef_fd", simple_key 0xAA, toc_len 0x198).

usage:  python tools/engine_paz_ef4.py <image_pre_stage2.bin> [lo] [hi]
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine_paz import Blowfish

PAZ = Path(r"F:\Galgame\_extract\085-Ef A Fairy Tale of the Two"
           r"\天使的日曜日(精简版)（高质量）\scr_sc.paz")
HDR = 0x24


def load_toc() -> bytes:
    d = PAZ.read_bytes()
    sk = d[0x23]
    toc_len = struct.unpack_from("<I", bytes(b ^ sk for b in d[0x20:0x24]), 0)[0]
    return bytes(b ^ sk for b in d[HDR:HDR + toc_len])


def parse(toc_plain: bytes) -> list[tuple[str, int, int, int, int, int]]:
    if len(toc_plain) < 8:
        return []
    count = struct.unpack_from("<I", toc_plain, 0)[0]
    if not 0 < count < 0x20000:
        return []
    pos, out = 4, []
    try:
        for _ in range(count):
            end = toc_plain.index(0, pos)
            name = toc_plain[pos:end]
            if not name or not all(0x20 <= c < 0x7F for c in name):
                return []
            pos = end + 1
            off, orig, ln, padded, comp = struct.unpack_from("<QIIII", toc_plain, pos)
            pos += 24
            if padded % 8 or padded > 0x400000 or orig > 0x8000000:
                return []
            out.append((name.decode("latin1"), off, orig, ln, padded, comp))
        return out
    except (ValueError, struct.error):
        return []


def variants(block: bytes) -> list[tuple[str, bytes]]:
    return [("raw", block), ("rev", block[::-1]),
            ("u32rev", b"".join(block[i:i + 4][::-1] for i in range(0, len(block), 4)))]


def main(argv: list[str]) -> int:
    img = Path(argv[1] if len(argv) > 1 else "out/085_ef/image_pre_stage2.bin").read_bytes()
    lo = int(argv[2], 0) if len(argv) > 2 else 0xB9000
    hi = int(argv[3], 0) if len(argv) > 3 else 0xBD000
    toc = load_toc()
    print("toc %d bytes, first16 %s" % (len(toc), toc[:16].hex()))
    hits = 0
    tried = 0
    for base in range(lo, hi - 32, 4):
        for tag, key in variants(img[base:base + 32]):
            tried += 1
            plain = Blowfish(key).decrypt(toc)
            ents = parse(plain)
            if ents:
                hits += 1
                print("HIT %06x %s key=%s count=%d" % (base, tag, key.hex(), len(ents)))
                for e in ents[:10]:
                    print("   ", e)
    print("tried", tried, "hits", hits)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
