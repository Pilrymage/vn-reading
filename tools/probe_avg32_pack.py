#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""AVG32 (`PACL`) probe: find the compression behind the nested `PACK` header.

Kanon's Chinese `DAT\\SEEN.TXT` is a PACL archive of `SEENxxx.TXT` entries, and
each entry starts with its own `PACK` header carrying two lengths. The whole file
contains no plaintext kana, so the payload really is packed; this tries the NLS
decompressor that RealLive uses (same publisher, adjacent engine generation)
plus zlib, and scores each candidate by kana density.
"""
from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine_reallive import decompress  # noqa: E402

PATH = r"F:\Galgame\_extract\083-Kanon\KANON（汉化）\DAT\SEEN.TXT"


def score(b: bytes) -> float:
    if not b:
        return -1e9
    s = b.decode("cp932", "replace")
    n = max(len(s), 1)
    hira = sum(1 for c in s if "\u3040" <= c <= "\u309f")
    han = sum(1 for c in s if "\u4e00" <= c <= "\u9fff")
    half = sum(1 for c in s if "\uff61" <= c <= "\uff9f")
    bad = s.count("\ufffd")
    return (hira * 3 + han - half * 5 - bad * 10) / n


def main() -> None:
    b = Path(PATH).read_bytes()
    count = struct.unpack_from("<I", b, 0x10)[0]
    print(f"PACL count={count}")
    for k in range(3):
        base = 0x20 + k * 32
        name = b[base:base + 16].split(b"\0")[0].decode("ascii", "replace")
        off, a, c, one = struct.unpack_from("<IIII", b, base + 16)
        blk = b[off:off + a]
        magic = blk[:4]
        p1, p2 = struct.unpack_from("<II", blk, 8)
        print(f"\n[{k}] {name} off={off:#x} outer(a={a},b={c},d={one}) magic={magic} pack=({p1},{p2})")

        cands = {
            "raw[16:]": blk[16:],
            "nls(16, p2)": None,
            "nls(16, p1)": None,
            "zlib(16)": None,
            "nls(0, p2)": None,
        }
        try:
            cands["nls(16, p2)"] = decompress(blk[16:], p2)
        except Exception:  # noqa: BLE001
            pass
        try:
            cands["nls(16, p1)"] = decompress(blk[16:], p1)
        except Exception:  # noqa: BLE001
            pass
        try:
            cands["nls(0, p2)"] = decompress(blk, p2)
        except Exception:  # noqa: BLE001
            pass
        for wbits in (15, -15, 31):
            try:
                cands[f"zlib(16,w{wbits})"] = zlib.decompressobj(wbits).decompress(blk[16:], 200000)
            except Exception:  # noqa: BLE001
                continue
        for label, out in cands.items():
            if out is None:
                continue
            print(f"   {label:16s} len={len(out):>7} score={score(out):+.3f}  {out[:40]!r}")


if __name__ == "__main__":
    main()
