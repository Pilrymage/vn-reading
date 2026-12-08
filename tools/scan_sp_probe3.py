#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Third probe: is the decompressed `.dbs` buffer already final?

The LZSS decode reproduces `org_size` exactly, but the buffer is dominated by
two dword families (`.. .. C7 90 71` / `.. .. 9B 49`) and scores *below* random
on a UTF-16 text metric, so either a second transform exists or the LZSS
tokenisation is subtly wrong.

This probe (a) measures how exactly each decode consumes its input, (b) tries
every plausible flag/token variant, (c) tries second-layer transforms.
"""
from __future__ import annotations

import collections
import struct
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_siglus as S  # noqa: E402

DAT = Path(r"F:\Galgame\_extract\091-Summer Pockets\Summer Pockets\dat")
KEY = bytes.fromhex("2d62f489")


def raw_body(name: str) -> bytes:
    return (DAT / name).read_bytes()[4:]


def lzss(src: bytes, *, lit_bit: int = 1, msb_first: bool = False,
         off_shift: int = 4, off_mask: int = 0, len_bits: int = 4,
         len_add: int = 2) -> tuple[bytes, int, int, int]:
    """Parameterised Siglus-LZSS.  Returns (out, org, pos, end)."""
    arc, org = struct.unpack_from("<II", src, 0)
    end = min(arc, len(src))
    out = bytearray()
    pos = 8
    while len(out) < org and pos < end:
        flags = src[pos]
        pos += 1
        for k in range(8):
            if len(out) >= org or pos >= end:
                break
            bit = (flags >> (7 - k)) & 1 if msb_first else (flags >> k) & 1
            if bit == lit_bit:
                out.append(src[pos])
                pos += 1
            else:
                if pos + 2 > end:
                    pos = end
                    break
                tok = src[pos] | (src[pos + 1] << 8)
                pos += 2
                if off_mask:
                    off = tok & off_mask
                    ln = (tok >> (16 - len_bits)) + len_add
                else:
                    off = tok >> off_shift
                    ln = (tok & ((1 << len_bits) - 1)) + len_add
                if off == 0 or off > len(out):
                    pos = end
                    break
                si = len(out) - off
                for _ in range(ln):
                    if len(out) >= org:
                        break
                    out.append(out[si])
                    si += 1
    return bytes(out), org, pos, end


TEXT_RANGES = [(0x20, 0x7E), (0x3000, 0x30FF), (0x3040, 0x309F), (0x4E00, 0x9FFF),
               (0xFF00, 0xFFEF), (0x2010, 0x203B)]


def score_text(buf: bytes) -> float:
    n = (len(buf) // 2) * 2
    if n < 2:
        return 0.0
    w = np.frombuffer(buf[:n], dtype="<u2")
    good = np.zeros(w.shape, dtype=bool)
    for lo, hi in TEXT_RANGES:
        good |= (w >= lo) & (w <= hi)
    return float(good.mean())


def main() -> None:
    names = ["chara_name.dbs", "sfight_base.dbs", "99_record.dbs", "10_Prologue.dbs"]
    print("=== decode exactness (current variant)")
    for n in names:
        src = S.xor_cycle_fast(raw_body(n), KEY)
        out, org, pos, end = lzss(src)
        print(f"  {n:16s} arc={end:>8d} pos_end={pos:>8d} leftover={end-pos:>6d} "
              f"out={len(out):>8d}/{org} score={score_text(out):.3f}")

    print("\n=== variants (score = utf16 text fraction; random ~0.33)")
    for n in ("chara_name.dbs", "99_record.dbs"):
        src = S.xor_cycle_fast(raw_body(n), KEY)
        print(f"  {n}")
        for lit in (1, 0):
            for msb in (False, True):
                for shift, mask, lbits in ((4, 0, 4), (5, 0, 5), (3, 0, 3),
                                           (0, 0xFFF, 4), (0, 0x0FFF, 4), (0, 0xFF00, 8)):
                    for add in (2, 3):
                        out, org, pos, end = lzss(src, lit_bit=lit, msb_first=msb,
                                                  off_shift=shift, off_mask=mask,
                                                  len_bits=lbits, len_add=add)
                        exact = (len(out) == org)
                        sc = score_text(out)
                        if exact or sc > 0.45:
                            print(f"    lit={lit} msb={msb} shift={shift} mask={mask:#x} "
                                  f"add={add}: out={len(out)}/{org} exact={exact} score={sc:.3f}")

    print("\n=== second-layer transforms on 10_Prologue (decoded with current variant)")
    src = S.xor_cycle_fast(raw_body("10_Prologue.dbs"), KEY)
    base, org, _, _ = lzss(src)
    tests = {"identity": base}
    b = np.frombuffer(base, dtype=np.uint8)
    # prefix xor decode, strides 1/2/4
    for st in (1, 2, 4):
        out = b.copy()
        for i in range(len(out) - st - 1, -1, -1):
            out[i + st] ^= out[i]
        tests[f"prefixxor{st}"] = out.tobytes()
    for st in (1, 2, 4):
        out = b.astype(np.int16)
        acc = out.copy()
        for i in range(1, len(out)):
            pass
        tests.pop(f"prefixadd{st}", None)
    # bit reverse each byte
    lut = np.array([int(f"{x:08b}"[::-1], 2) for x in range(256)], dtype=np.uint8)
    tests["bitrev"] = lut[b].tobytes()
    # nibble swap
    tests["nibbleswap"] = (((b & 0x0F) << 4) | (b >> 4)).tobytes()
    # byte-swap each word
    w = np.frombuffer(base[:len(base) // 2 * 2], dtype="<u2")
    tests["wordswap"] = w.byteswap().tobytes()
    for k, v in tests.items():
        print(f"  {k:14s} score={score_text(v):.3f}")

    print("\n=== how many dwords are small ints?")
    dw = np.frombuffer(base[:len(base) // 4 * 4], dtype="<u4")
    print("  prologue dwords:", len(dw), " <0x1000:", int((dw < 0x1000).sum()),
          " top byte share:", collections.Counter(base).most_common(1)[0][1] / len(base))


if __name__ == "__main__":
    main()
