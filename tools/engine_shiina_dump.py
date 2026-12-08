# -*- coding: utf-8 -*-
"""061 r4: dump the decrypted index stream of every AYAL_*.WAR and look at it."""
from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

from engine_shiina_iso import (MAX_INDEX_LENGTH, decrypt, probe_inflate,
                               xor_index_t)

GAME = Path(r"F:\Galgame\_extract\061-Ayakashibito\Future-h")


def hd(b: bytes, base: int, n: int = 64) -> str:
    out = []
    for o in range(0, min(len(b), n), 16):
        seg = b[o:o + 16]
        out.append(f"  {base + o:06x}  {' '.join(f'{x:02x}' for x in seg)}"
                   f"  |{''.join(chr(x) if 32 <= x < 127 else '.' for x in seg)}|")
    return "\n".join(out)


def main() -> None:
    print(f"{'file':14s} {'size':>10} {'idx':>9} {'avail':>7}  "
          f"{'dec+8':8s} {'78da':4s} {'brk':>5}  note")
    for p in sorted(GAME.glob("AYAL_*.WAR")):
        data = p.read_bytes()
        if data[:4] != b"WARC":
            print(f"{p.name:14s} {len(data):>10}   not-WARC")
            continue
        ver = 100 + (data[7] - 0x30) * 10
        idx = 0xF182AD82 ^ struct.unpack_from("<I", data, 8)[0]
        avail = len(data) - idx
        if idx >= len(data):
            print(f"{p.name:14s} {len(data):>10} {idx:>9x} idx>size")
            continue
        n = min(avail, MAX_INDEX_LENGTH)
        buf = bytearray(data[idx:idx + n])
        decrypt(buf, MAX_INDEX_LENGTH, 1024, ver)
        xor_index_t(buf, idx)
        head = bytes(buf[8:12])
        ok78 = head[:2] == b"\x78\xda"
        brk = "-"
        note = ""
        if ok78:
            ok, pos, err, olen = probe_inflate(bytes(buf[8:n]))
            brk = f"{pos}"
            note = f"{'OK' if ok else err[:34]} out={olen}"
        print(f"{p.name:14s} {len(data):>10} {idx:>9x} {avail:>7}  "
              f"{head.hex():8s} {str(ok78):4s} {brk:>5}  {note}")

    print("\n--- AYAL_T1.WAR full decrypted index (first 96 bytes) ---")
    data = (GAME / "AYAL_T1.WAR").read_bytes()
    idx = 0xF182AD82 ^ struct.unpack_from("<I", data, 8)[0]
    n = min(len(data) - idx, MAX_INDEX_LENGTH)
    buf = bytearray(data[idx:idx + n])
    decrypt(buf, MAX_INDEX_LENGTH, 1024, 170)
    xor_index_t(buf, idx)
    print(hd(bytes(buf), 0, 96))
    print("  ... tail of real region:")
    print(hd(bytes(buf[n - 32:]), n - 32, 32))

    print("\n--- AYAL_T0.WAR full decrypted index (133 bytes) ---")
    data = (GAME / "AYAL_T0.WAR").read_bytes()
    idx = 0xF182AD82 ^ struct.unpack_from("<I", data, 8)[0]
    n = len(data) - idx
    buf = bytearray(data[idx:])
    decrypt(buf, MAX_INDEX_LENGTH, 1024, 170)
    xor_index_t(buf, idx)
    print(hd(bytes(buf), 0, n))
    print("\n  T0 raw tail:")
    print(hd(data[idx:], idx, n))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
