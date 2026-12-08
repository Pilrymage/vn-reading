# -*- coding: utf-8 -*-
"""061 r4: is there ANY valid zlib/deflate stream in these WAR files?

Two questions:
  A) raw file: the entry payloads are documented to carry a plaintext zlib
     header at payload+8 ("78 9C").  Do those actually inflate in the clear?
     If yes, the deflate data in the container is ordinary zlib and only the
     key handling is in question.  If no, the container's stored bytes are not
     plain zlib either.
  B) decrypted index: scan every offset for a legal zlib header and try to
     inflate, so a wrong +8 assumption cannot hide the stream.
"""
from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

from engine_shiina_iso import MAX_INDEX_LENGTH, decrypt, xor_index_t

GAME = Path(r"F:\Galgame\_extract\061-Ayakashibito\Future-h")


def try_inflate(z: bytes, limit: int = 1 << 22) -> tuple[bool, int]:
    d = zlib.decompressobj()
    out = b""
    try:
        for i, byte in enumerate(z):
            out += d.decompress(bytes([byte]))
            if len(out) > limit:
                return True, len(out)
            if d.eof:
                return True, len(out)
    except zlib.error:
        return False, len(out)
    return False, len(out)


def scan_plain(name: str, data: bytes, want: bytes) -> None:
    hits = ok = 0
    best = (0, -1, -1)
    pos = 0
    while True:
        p = data.find(want, pos)
        if p < 0:
            break
        pos = p + 1
        hits += 1
        good, n = try_inflate(data[p:p + 200000])
        if good and n > 64:
            ok += 1
            if n > best[0]:
                best = (n, p, hits)
    print(f"  {name:14s} {want.hex()} found={hits:5d} inflating={ok:5d} "
          + (f"best={best[0]} bytes @0x{best[1]:x}" if best[0] else ""))


def main() -> None:
    for name in ("AYAL_T0.WAR", "AYAL_T1.WAR", "AYAL_S0.WAR"):
        data = (GAME / name).read_bytes()
        print(f"\n===== {name} size={len(data)}")
        for want in (b"\x78\x9c", b"\x78\xda", b"\x78\x01", b"\x78\x5e"):
            scan_plain(name, data, want)

    print("\n--- decrypted index: every offset with a legal zlib header ---")
    for name in ("AYAL_T1.WAR", "AYAL_A0.WAR", "AYAL_C0.WAR"):
        data = (GAME / name).read_bytes()
        idx = 0xF182AD82 ^ struct.unpack_from("<I", data, 8)[0]
        n = min(len(data) - idx, MAX_INDEX_LENGTH)
        buf = bytearray(data[idx:idx + n])
        decrypt(buf, MAX_INDEX_LENGTH, 1024, 170)
        xor_index_t(buf, idx)
        found = []
        for s in range(0, n - 2):
            if buf[s] & 0x0F != 8:
                continue
            if ((buf[s] << 8) | buf[s + 1]) % 31:
                continue
            good, olen = try_inflate(bytes(buf[s:n]))
            if good and olen > 40:
                found.append((s, olen))
        print(f"  {name:14s} legal headers found={len(found)} {found[:6]}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
