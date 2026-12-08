# -*- coding: utf-8 -*-
"""061 r4: variant sweep on the ShiinaRio index stream.

Pinned facts (see data/engine_trials/shiina.json): AYA.ISO holds a byte-identical
AYAL_T0.WAR; open_war @0x43fe70 is ReadFile(0xA0000) -> Decrypt(buf,0xA0000) ->
dword ^= index_offset -> 0x441640 XORs 0x55 and demands inflate()==Z_STREAM_END;
the Decrypt loop @0x440fa7..0x441045 is exactly
    d = data[i] ^ (Rand>>24); d = RotByteR(d,1); d ^= K[n] ^ K[x];
    data[i] = d; x = d % strlen(K); ++n (wrap at strlen(K))
so the cipher itself is not in doubt.  11 of 17 indexes still decrypt to 78 DA
at +8 and then fail deflate from the first deflate byte (+10).

Because the cipher state at +10 is *forced* once +8/+9 are right, the only place
a mismatch can hide is a per-byte ingredient that our model gets right for the
first eight iterations and wrong afterwards, or the post-transform.  This tool
sweeps every such knob, keeps only the runs that still produce a legal zlib
header, and reports which ones inflate.
"""
from __future__ import annotations

import math
import struct
import sys
import zlib
from pathlib import Path

from engine_shiina_iso import CRYPTKEY, MAX_INDEX_LENGTH, Dec, sbyte

GAME = Path(r"F:\Galgame\_extract\061-Ayakashibito\Future-h")
KL = len(CRYPTKEY)


def cipher(raw: bytes, dlen: int, ver: int, x0: int, ck: str) -> bytearray:
    buf = bytearray(raw)
    d = Dec(ver)
    d.rand = dlen & 0xFFFFFFFF
    a = sbyte(buf[0]) ^ sbyte(dlen)
    b = sbyte(buf[1]) ^ sbyte(dlen // 2)
    d.rand ^= int(d.helper1(a) * 100000000.0) & 0xFFFFFFFF
    token = 0.0
    if a or b:
        den = a * a + b * b
        token = math.acos(a / math.sqrt(den)) / math.pi * 180.0
    if b < 0:
        token = 360.0 - token
    x = x0 if x0 >= 0 else (d.helper2(token) & 0xFF)
    x %= KL
    start = {"i0": 0, "i1": 1, "i2": 2, "i4": 4, "i8": 8}.get(ck, 2)
    n = 0
    for i in range(start, min(dlen, 1024, len(buf))):
        c = buf[i]
        if ck == "rand_after":
            v = c ^ ((d.rand >> 24) & 0xFF)
            d.next_rand()
        elif ck == "rand16":
            d.next_rand()
            v = c ^ ((d.rand >> 16) & 0xFF)
        elif ck == "rand8":
            d.next_rand()
            v = c ^ ((d.rand >> 8) & 0xFF)
        elif ck == "rand0":
            d.next_rand()
            v = c ^ (d.rand & 0xFF)
        else:
            v = c ^ ((d.next_rand() >> 24) & 0xFF)
        if ck == "no_rot":
            pass
        elif ck == "rotL":
            v = ((v << 1) | (v >> 7)) & 0xFF
        elif ck == "rot_after":
            v ^= CRYPTKEY[n] ^ CRYPTKEY[x]
            v = ((v >> 1) | ((v & 1) << 7)) & 0xFF
            buf[i] = v
            x = v % KL
            n = (n + 1) % KL
            continue
        else:
            v = ((v >> 1) | ((v & 1) << 7)) & 0xFF
        if ck == "nfirst":
            n = (n + 1) % KL
            v ^= CRYPTKEY[n] ^ CRYPTKEY[x]
        else:
            v ^= CRYPTKEY[n] ^ CRYPTKEY[x]
        buf[i] = v
        if ck == "x_pre":
            x = c % KL
        else:
            x = v % KL
        if ck != "nfirst":
            n = (n + 1) % KL
    return buf


def post(buf: bytearray, idx: int, pk: str) -> None:
    n = len(buf)
    if pk in ("garbro", "idx55"):
        for i in range(n // 4):
            struct.pack_into("<I", buf, 4 * i,
                             struct.unpack_from("<I", buf, 4 * i)[0] ^ idx)
        for i in range(n if pk == "garbro" else n):
            buf[i] ^= 0x55
    elif pk == "idx":
        for i in range(n // 4):
            struct.pack_into("<I", buf, 4 * i,
                             struct.unpack_from("<I", buf, 4 * i)[0] ^ idx)
    elif pk == "only55":
        for i in range(n):
            buf[i] ^= 0x55
    elif pk == "idx_from8":
        for i in range(8, n, 4):
            struct.pack_into("<I", buf, i,
                             struct.unpack_from("<I", buf, i)[0] ^ idx)
        for i in range(n):
            buf[i] ^= 0x55
    elif pk == "none":
        pass


def inflate(z: bytes) -> tuple[int, int, str]:
    dobj = zlib.decompressobj()
    out = b""
    for i, byte in enumerate(z):
        try:
            out += dobj.decompress(bytes([byte]))
        except zlib.error as e:
            return -1, len(out), str(e)
        if dobj.eof:
            return i, len(out), "eof"
    return -2, len(out), "needs-more"


def main() -> None:
    cks = ["i2", "rot_after", "no_rot", "rotL", "x_pre", "nfirst", "rand_after",
           "i0", "i1", "i4", "i8", "rand16", "rand8", "rand0"]
    pks = ["garbro", "idx", "only55", "idx_from8", "none"]
    for name in ("AYAL_T1.WAR", "AYAL_A0.WAR", "AYAL_C0.WAR", "AYAL_T0.WAR"):
        data = (GAME / name).read_bytes()
        ver = 100 + (data[7] - 0x30) * 10
        idx = 0xF182AD82 ^ struct.unpack_from("<I", data, 8)[0]
        if idx >= len(data):
            continue
        raw = data[idx:]
        n = min(len(raw), MAX_INDEX_LENGTH)
        raw = raw[:n]
        print(f"\n===== {name} idx=0x{idx:x} avail={n}")
        for ck in cks:
            for pk in pks:
                buf = cipher(raw, MAX_INDEX_LENGTH, ver, -1, ck)
                post(buf, idx, pk)
                if buf[8] != 0x78 or ((buf[8] << 8) | buf[9]) % 31:
                    continue
                pos, olen, err = inflate(bytes(buf[8:n]))
                star = "  <== INFLATES" if pos >= 0 else ""
                print(f"  cipher={ck:10s} post={pk:9s} hdr={bytes(buf[8:12]).hex()} "
                      f"pos={pos:5d} out={olen}{star} {err[:30]}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
