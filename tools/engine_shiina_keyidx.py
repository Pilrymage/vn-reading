# -*- coding: utf-8 -*-
"""061 r4: the decrypted index is 78 DA at +8,+9 and garbage from +10.

Facts nailed down before this tool (see data/engine_trials/shiina.json):
  * AYA.ISO's AYAL_T0.WAR is byte identical to the pre-installed copy.
  * Ayakasi.exe open_war @0x43fe70 is: ReadFile(0xA0000) -> Decrypt(buf,0xA0000)
    -> whole-buffer dword ^= index_offset -> 0x441640(src=buf+8, len=0x9FFF8,
    key=0xAAAAAAAA) which XORs 0x55 and then demands inflate() == Z_STREAM_END.
    That is exactly GARbro's WarcEncryption.cs, so the pipeline is settled.
  * 11 of 17 AYAL_*.WAR decrypt to 78 DA at index+8, i.e. the cipher state is
    provably correct for buffer offsets 2..9 (x at +10 = buf[9] % 64 = 26 and
    n = 8 are therefore forced as well).

If the state at +10 and the key byte K[8] were right, buf[10] would be forced
too, and it would be a legal deflate byte.  It never is.  So the disagreement
must be in exactly one of the two per-byte ingredients that first become
observable at iteration 8: K[n] (n = 8) or the Rand byte.  This tool re-runs
the content cipher while shifting the CryptKey index by n_off and forcing all
64 possible start keys x0, keeps only the runs that still produce the 78 DA
header (so everything upstream stays pinned), and asks which of them inflates.
"""
from __future__ import annotations

import math
import struct
import sys
import zlib
from pathlib import Path

from engine_shiina_iso import CRYPTKEY, MAX_INDEX_LENGTH, Dec, sbyte

GAME = Path(r"F:\Galgame\_extract\061-Ayakashibito\Future-h")


def decrypt_shift(raw: bytes, dlen: int, cap: int, version: int,
                  x0: int, n_off: int) -> bytearray:
    buf = bytearray(raw)
    d = Dec(version)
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
    if x0 is None:
        x = d.helper2(token) & 0xFF
    else:
        x = x0
    x %= len(CRYPTKEY)
    eff = min(dlen, cap, len(buf))
    n = n_off % len(CRYPTKEY)
    for i in range(2, eff):
        v = buf[i] ^ ((d.next_rand() >> 24) & 0xFF)
        v = ((v >> 1) | ((v & 1) << 7)) & 0xFF
        v ^= CRYPTKEY[n] ^ CRYPTKEY[x]
        buf[i] = v
        x = v % len(CRYPTKEY)
        n = (n + 1) % len(CRYPTKEY)
    return buf


def post(buf: bytearray, idx: int) -> None:
    for i in range(len(buf) // 4):
        v = struct.unpack_from("<I", buf, 4 * i)[0] ^ idx
        struct.pack_into("<I", buf, 4 * i, v)
    for i in range(len(buf)):
        buf[i] ^= 0x55


def try_z(z: bytes) -> tuple[int, int, str]:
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
    for name in ("AYAL_T0.WAR", "AYAL_T1.WAR", "AYAL_A0.WAR", "AYAL_C0.WAR"):
        data = (GAME / name).read_bytes()
        ver = 100 + (data[7] - 0x30) * 10
        idx = 0xF182AD82 ^ struct.unpack_from("<I", data, 8)[0]
        if idx >= len(data):
            continue
        raw = data[idx:]
        n_avail = min(len(raw), MAX_INDEX_LENGTH)
        raw = raw[:n_avail]
        print(f"\n===== {name} idx=0x{idx:x} avail={n_avail}")
        kept = good = 0
        for n_off in range(64):
            for x0 in [None] + list(range(64)):
                buf = decrypt_shift(raw, MAX_INDEX_LENGTH, 1024, ver, x0, n_off)
                post(buf, idx)
                if buf[8:10] != b"\x78\xda":
                    continue
                kept += 1
                pos, olen, err = try_z(bytes(buf[8:n_avail]))
                if pos >= 0 or pos == -2:
                    good += 1
                    print(f"  n_off={n_off:2d} x0={x0} -> inflate pos={pos} "
                          f"out={olen} {err}")
                    print(f"    hdr={bytes(buf[8:24]).hex()}")
        print(f"  kept(78da)={kept}  inflating={good}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
