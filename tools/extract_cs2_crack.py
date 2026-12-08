#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""CatSystem2 key recovery: verify V_CODE1 against `direct.dat`, then crack KIF.

Ground truth from the TriggersTools "Key Files" wiki:
    seed   = GenerateTocSeed(V_CODE1)                # CRC-32/BZIP2 variant
    mt     = MT19937.SetSeed(seed); 32 draws
    key    = draws[0:16]  -> 64 bytes (Blowfish key)
    data   = draws[16:32] -> 64 bytes (plaintext)
    file   = Blowfish_encrypt(key, data)              # written as direct.dat

So `direct.dat` is a **64-byte checksum of V_CODE1**: reproduce it and the MT,
the CRC variant and the cipher are all proven correct at once.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from Crypto.Cipher import Blowfish  # noqa: E402

N, M = 624, 397
MATRIX_A = 0x9908B0DF
UPPER_MASK = 0x80000000
LOWER_MASK = 0x7FFFFFFF


class MT19937:
    """mt19937int.c 1999/10/29 (the variant CatSystem2 embeds)."""

    def __init__(self, variant: str = "991029") -> None:
        self.v = variant
        self.mt = [0] * N
        self.mti = N + 1

    def set_seed(self, s: int) -> None:
        s &= 0xFFFFFFFF
        mt = self.mt
        if self.v == "991029":
            for i in range(N):
                mt[i] = s & 0xFFFF0000
                s = (69069 * s + 1) & 0xFFFFFFFF
                mt[i] |= (s & 0xFFFF0000) >> 16
                s = (69069 * s + 1) & 0xFFFFFFFF
        elif self.v == "980409":
            mt[0] = s
            for i in range(1, N):
                mt[i] = (69069 * mt[i - 1]) & 0xFFFFFFFF
        else:
            mt[0] = s
            for i in range(1, N):
                mt[i] = (1812433253 * (mt[i - 1] ^ (mt[i - 1] >> 30)) + i) & 0xFFFFFFFF
        self.mti = N

    def _twist(self) -> None:
        mt = self.mt
        for kk in range(N - M):
            y = (mt[kk] & UPPER_MASK) | (mt[kk + 1] & LOWER_MASK)
            mt[kk] = mt[kk + M] ^ (y >> 1) ^ (MATRIX_A if y & 1 else 0)
        for kk in range(N - M, N - 1):
            y = (mt[kk] & UPPER_MASK) | (mt[kk + 1] & LOWER_MASK)
            mt[kk] = mt[kk + (M - N)] ^ (y >> 1) ^ (MATRIX_A if y & 1 else 0)
        y = (mt[N - 1] & UPPER_MASK) | (mt[0] & LOWER_MASK)
        mt[N - 1] = mt[M - 1] ^ (y >> 1) ^ (MATRIX_A if y & 1 else 0)
        self.mti = 0

    def gen(self) -> int:
        if self.mti >= N:
            if self.mti == N + 1:
                self.set_seed(4357)
            self._twist()
        y = self.mt[self.mti]
        self.mti += 1
        y ^= y >> 11
        y ^= (y << 7) & 0x9D2C5680
        y ^= (y << 15) & 0xEFC60000
        y ^= y >> 18
        return y & 0xFFFFFFFF


def gen_toc_seed(s: bytes | str) -> int:
    """CRC-32/BZIP2 variant, negated after every byte (not just at the end)."""
    if isinstance(s, str):
        s = s.encode("latin-1", "replace")
    crc = 0xFFFFFFFF
    for byte in s:
        crc ^= byte << 24
        for _ in range(8):
            if crc & 0x80000000:
                crc = ((crc << 1) ^ 0x04C11DB7) & 0xFFFFFFFF
            else:
                crc = (crc << 1) & 0xFFFFFFFF
        crc = (~crc) & 0xFFFFFFFF
    return crc


def key_file(vcode1: str, variant: str = "991029") -> tuple[bytes, bytes]:
    """Reproduce a Cs2 key file (e.g. direct.dat) from V_CODE1."""
    seed = gen_toc_seed(vcode1)
    mt = MT19937(variant)
    mt.set_seed(seed)
    draws = [mt.gen() for _ in range(32)]
    blob = b"".join(struct.pack("<I", d) for d in draws)
    key, data = blob[:64], blob[64:128]
    return Blowfish.new(key, Blowfish.MODE_ECB).encrypt(data), data


def try_vcode(exe_dir: Path, vcode1: str) -> bool:
    kf = exe_dir / "direct.dat"
    if not kf.exists():
        print("  (no direct.dat)")
        return False
    want = kf.read_bytes()
    for variant in ("991029", "980409", "modern"):
        got, _ = key_file(vcode1, variant)
        ok = got == want
        print(f"  v_code={vcode1!r} MT={variant:7s} match={ok} "
              f"got={got[:12].hex()} want={want[:12].hex()}")
        if ok:
            return True
    return False


def main() -> None:
    for arg in sys.argv[1:]:
        d = Path(arg)
        print(f"=== {d}")
        for vc in ("WM-E4ZLAL6S", "LA-E44L5V8P", "open_cs2"):
            if try_vcode(d, vc):
                print("  ^^^ V_CODE1 confirmed")
                break


if __name__ == "__main__":
    main()
