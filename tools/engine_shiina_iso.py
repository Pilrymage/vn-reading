# -*- coding: utf-8 -*-
"""061 round 4: locate WHY the decrypted WARC index will not inflate.

Round 3 proved the cipher implementation matches both the engine machine code
and GARbro's WarcEncryption.cs, yet 17/17 indexes fail to inflate, always from
stream byte 3.  Round 4 first proved the ISO copy of AYAL_T0.WAR is byte
identical to the pre-installed one, so the data is not the difference.  That
leaves the *call parameters* of Decrypt():

  GARbro DecryptIndex() calls Decrypt (index, 0, index.Length) where index is a
  freshly allocated byte[MaxIndexLength] -> data_length = 0xA0000.  Inside
  DoEncryption: effective_length = min (data_length, 1024) so only the first
  1024 bytes get the content cipher, and `data_length != MaxIndexLength` is
  false so the per-entry `fac` branch (which burns one extra Rand and can run
  DecryptHelper4) is skipped.

  The engine call observed by round 3's unicorn trace was
  ReadFile(0xA0000) -> Decrypt(buf, 0xA0000).  If the engine instead passes the
  byte count ReadFile actually filled (a 55 KB archive leaves only 133 bytes of
  index), data_length becomes 133 and THREE things change at once: a/b,
  Rand = data_length, and the fac branch becomes live.

The fac branch only reaches the cipher through
`x = (fac + helper2(token) % 64)`, and x is 6 bits wide, so ramming all 64
possible start key indexes covers every fac variant without needing the
embedded ShiinaImage.  Each hypothesis is scored by whether the zlib stream at
index+8 actually inflates.
"""
from __future__ import annotations

import math
import struct
import sys
import zlib

# CryptKey @0x478a34 in Ayakasi.exe (strlen = 64), see tools/engine_shiina_warc.py
CRYPTKEY = (b"Crypt Type Yoshikun - Copyright(C) 2000 Y.Yamada/STUDIO "
            b"\x82\xe6\x82\xb5\x82\xad\x82\xf1")
MAX_INDEX_LENGTH = 0xA0000
GAME = "F:\\Galgame\\_extract\\061-Ayakashibito\\Future-h\\"


def sbyte(v: int) -> int:
    v &= 0xFF
    return v - 256 if v >= 128 else v


class Dec:
    """Faithful port of GARbro ShiinaRio.Decoder with the knobs exposed."""

    def __init__(self, version: int) -> None:
        self.version = version
        self.rand = 0

    def next_rand(self) -> int:
        self.rand = (1566083941 * self.rand + 1) & 0xFFFFFFFF
        return self.rand

    def helper1(self, a: float) -> float:
        if a < 0:
            return -self.helper1(-a)
        if a < 18.0:
            v0 = a
            v1 = a
            v2 = -(a * a)
            j = 3
            while j < 1000:
                v1 *= v2 / (j * (j - 1))
                v0 += v1 / j
                if v0 == v2:
                    break
                j += 2
            return v0
        flags = 0
        v0_l = 0.0
        v1 = 0.0
        div = 1 / a
        v1_h = 2.0
        v0_h = 2.0
        v1_l = 0.0
        v0 = 0.0
        i = 0
        while True:
            v0 += div
            i += 1
            div *= i / a
            if v0 < v0_h:
                v0_h = v0
            else:
                flags |= 1
            v1 += div
            i += 1
            div *= i / a
            if v1 < v1_h:
                v1_h = v1
            else:
                flags |= 2
            v0 -= div
            i += 1
            div *= i / a
            if v0 > v0_l:
                v0_l = v0
            else:
                flags |= 4
            v1 -= div
            i += 1
            div *= i / a
            if v1 > v1_l:
                v1_l = v1
            else:
                flags |= 8
            if flags == 0xF:
                break
        return ((math.pi - math.cos(a) * (v0_l + v0_h))
                - (math.sin(a) * (v1_l + v1_h))) / 2.0

    def helper2(self, a: float) -> int:
        v3 = 0.0
        if a > 1.0:
            v0 = math.sqrt(a * 2 - 1)
            while True:
                v1 = 1 - self.next_rand() / 4294967296.0
                v2 = 2.0 * self.next_rand() / 4294967296.0 - 1.0
                if v1 * v1 + v2 * v2 > 1.0:
                    continue
                v2 /= v1
                v3 = v2 * v0 + a - 1.0
                if v3 <= 0:
                    continue
                v1 = (a - 1.0) * math.log(v3 / (a - 1.0)) - v2 * v0
                if v1 < -50.0:
                    continue
                if self.next_rand() / 4294967296.0 <= math.exp(v1) * (v2 * v2 + 1.0):
                    break
        else:
            v0 = math.e / (a + math.e)
            while True:
                v1 = self.next_rand() / 4294967296.0
                v2 = self.next_rand() / 4294967296.0
                if v1 < v0:
                    v3 = math.pow(v2, 1.0 / a) if a else 0.0
                    v1 = math.exp(-v3)
                else:
                    v3 = 1.0 - math.log(v2) if v2 else 0.0
                    v1 = math.pow(v3, a - 1.0)
                if self.next_rand() / 4294967296.0 < v1:
                    break
        return int(v3 * 256.0) & 0xFFFFFFFF

    def start_index(self, dlen: int, extra_rand: int, x0: int | None) -> int:
        self.rand = dlen & 0xFFFFFFFF
        if extra_rand:
            self.next_rand()               # `idx = NextRand() * len/2^32`
        return x0 or 0


def decrypt(buf: bytearray, dlen: int, eff_cap: int, version: int,
            extra_rand: int = 0, x0: int | None = None) -> bool:
    """DoEncryption(data, 0, dlen) then content cipher over min(dlen,eff_cap)."""
    if dlen < 3:
        return False
    d = Dec(version)
    d.rand = dlen & 0xFFFFFFFF
    a = sbyte(buf[0]) ^ sbyte(dlen)
    b = sbyte(buf[1]) ^ sbyte(dlen // 2)
    if extra_rand:
        d.next_rand()                  # ShiinaImage lookup in the fac branch
    d.rand ^= int(d.helper1(a) * 100000000.0) & 0xFFFFFFFF
    token = 0.0
    if a or b:
        den = a * a + b * b
        token = math.acos(a / math.sqrt(den)) / math.pi * 180.0 if den else 0.0
    if b < 0:
        token = 360.0 - token
    x = x0 if x0 is not None else d.helper2(token) & 0xFF
    x %= len(CRYPTKEY)
    eff = min(dlen, eff_cap, len(buf))
    if eff < 0:
        eff = 0
    n = 0
    kl = len(CRYPTKEY)
    for i in range(2, eff):
        v = buf[i] ^ ((d.next_rand() >> 24) & 0xFF)
        v = ((v >> 1) | ((v & 1) << 7)) & 0xFF          # RotByteR(v,1)
        v ^= CRYPTKEY[n] ^ CRYPTKEY[x]
        buf[i] = v
        x = v % kl
        n = (n + 1) % kl
    return True


def xor_index(idx: int, buf: bytearray, length: int) -> None:
    for i in range(length // 4):
        v = struct.unpack_from("<I", buf, 4 * i)[0] ^ idx
        struct.pack_into("<I", buf, 4 * i, v)
    key = (~170) & 0xFF
    for i in range(length):
        buf[i] ^= key


def xor_index_t(buf: bytearray, idx: int) -> None:
    """XorIndex restricted to the bytes that exist (keystream is positional)."""
    xor_index(idx, buf, len(buf))


def probe_inflate(z: bytes) -> tuple[bool, int, str, int]:
    """Feed one byte at a time; report the first byte where zlib balks."""
    dobj = zlib.decompressobj()
    out = b""
    for i, byte in enumerate(z):
        try:
            out += dobj.decompress(bytes([byte]))
        except zlib.error as e:
            return False, i, str(e), len(out)
        if dobj.eof and not dobj.unconsumed_tail:
            return True, i, "eof", len(out)
    return False, len(z), "needs-more", len(out)


def run(name: str) -> None:
    data = open(GAME + name, "rb").read()
    ver = 100 + (data[7] - 0x30) * 10
    idx = 0xF182AD82 ^ struct.unpack_from("<I", data, 8)[0]
    avail = len(data) - idx
    raw = data[idx:]
    n = min(avail, MAX_INDEX_LENGTH)          # bytes that actually exist
    print(f"\n===== {name} size={len(data)} idx=0x{idx:x} avail={avail} ver={ver}")
    print("raw  +0  :", " ".join(f"{b:02x}" for b in raw[:32]))

    hits = []
    seen = set()
    for len_name, dlen, extra in (("MAX", MAX_INDEX_LENGTH, 0),
                                  ("AVAIL", avail, 1),
                                  ("AVAIL-noextra", avail, 0)):
        for cap in (1024, MAX_INDEX_LENGTH):
            for x0 in [None] + list(range(64)):
                buf = bytearray(raw[:n])
                decrypt(buf, dlen, cap, ver, extra, x0)
                xor_index_t(buf, idx)
                if buf[8] != 0x78:
                    continue
                ok, pos, err, olen = probe_inflate(bytes(buf[8:n]))
                key = (buf[8:12].hex(), pos, err)
                print(f"  hdr={buf[8:12].hex()} len={len_name:12s} cap={cap:<6} "
                      f"x0={'auto' if x0 is None else x0:>4} "
                      f"break@{pos:5d} {err[:40]:40s} out={olen}")
                if ok:
                    hits.append((len_name, cap, x0, olen))
    if not hits:
        print("  -> no combination inflated")


def main() -> None:
    for f in ("AYAL_T0.WAR", "AYAL_T1.WAR", "AYAL_S0.WAR"):
        run(f)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
