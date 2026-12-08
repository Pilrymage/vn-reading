#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Second-layer analysis of the decompressed `*.dbs` buffers.

Established: `.dbs` = `[i32 1]` + LZSS( body ^ 2D 62 F4 89 repeating ) where
`arc_size == len(body)` exactly for all 37 files.  The decompressed buffer is
NOT plaintext -- it is dominated by two dword families (`.. .. C7 90 71` /
`.. .. 9B 49` in the big text files, `.. .. 0B 08` / `.. .. 00 30` in
`namae_all`).  This probe tries to find the second transform.

Scoring metric: fraction of utf-16le words that fall in a "text" range.  Random
bytes give ~0.35, real text > 0.85, so the metric separates cleanly.
"""
from __future__ import annotations

import collections
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_siglus as S  # noqa: E402

DAT = Path(r"F:\Galgame\_extract\091-Summer Pockets\Summer Pockets\dat")
KEY = bytes.fromhex("2d62f489")


def decode(name: str) -> bytes:
    b = (DAT / name).read_bytes()[4:]
    dec = S.lzss_unpack(S.xor_cycle_fast(b, KEY))
    return dec


def text_score(buf: bytes) -> float:
    n = (len(buf) // 2) * 2
    if n == 0:
        return 0.0
    w = struct.unpack_from(f"<{n // 2}H", buf, 0)
    good = 0
    for v in w:
        if 0x20 <= v < 0x7F or 0x3000 <= v <= 0x30FF or 0x4E00 <= v <= 0x9FFF \
           or 0xFF00 <= v <= 0xFFEF or 0x3040 <= v <= 0x309F or v == 0:
            good += 1
    return good / len(w)


def main() -> None:
    names = ["chara_name.dbs", "namae_all.dbs", "sfight_base.dbs",
             "10_Prologue.dbs", "99_record.dbs", "config_menu.dbs"]
    bufs = {n: decode(n) for n in names}

    print("=== raw score / dword structure")
    for n, d in bufs.items():
        cnt = collections.Counter(struct.unpack_from(f"<{len(d)//4}I", d, 0))
        top = cnt.most_common(4)
        # families = high 3 bytes of each dword
        fam = collections.Counter(d[i + 1:i + 4] for i in range(0, len(d) - 3, 4))
        print(f"  {n:18s} {len(d):>8d}B dwords={len(d)//4:>7d} top-dwords={[(hex(v), c) for v, c in top[:2]]}")
        print(f"     top high3: {[(k.hex(), c) for k, c in fam.most_common(4)]}  score={text_score(d):.3f}")

    # ---- candidate second transforms ---------------------------------------
    print("\n=== candidate transforms (score on 10_Prologue.dbs + namae_all.dbs)")
    d0 = bufs["10_Prologue.dbs"]
    d1 = bufs["namae_all.dbs"]
    cands: dict[str, bytes] = {}
    for name, buf in (("prologue", d0), ("namae", d1)):
        cands[f"{name}:identity"] = buf
        cands[f"{name}:bxor_idx"] = bytes(b ^ (i & 0xFF) for i, b in enumerate(buf))
        cands[f"{name}:bxor_28807"] = bytes(b ^ ((28807 * i) & 0xFF) for i, b in enumerate(buf))
        w = struct.unpack_from(f"<{len(buf)//2}H", buf, 0)
        cands[f"{name}:wxor_28807"] = struct.pack(f"<{len(w)}H", *[v ^ ((28807 * i) & 0xFFFF) for i, v in enumerate(w)])
        cands[f"{name}:wxor_idx"] = struct.pack(f"<{len(w)}H", *[v ^ (i & 0xFFFF) for i, v in enumerate(w)])
        dw = struct.unpack_from(f"<{len(buf)//4}I", buf, 0)
        cands[f"{name}:dxor_28807"] = struct.pack(f"<{len(dw)}I", *[v ^ ((28807 * i) & 0xFFFFFFFF) for i, v in enumerate(dw)])
        # prefix xor / delta
        out = bytearray(buf)
        for i in range(len(buf) - 1, 0, -1):
            out[i] = buf[i] ^ buf[i - 1]
        cands[f"{name}:bxor_prefix"] = bytes(out)
        out = bytearray(buf)
        for i in range(len(buf) - 1, 0, -1):
            out[i] = (buf[i] - buf[i - 1]) & 0xFF
        cands[f"{name}:bsub_prefix"] = bytes(out)
        # dword prefix xor
        dw2 = list(dw)
        for i in range(len(dw2) - 1, 0, -1):
            dw2[i] ^= dw2[i - 1]
        cands[f"{name}:dword_prefixxor"] = struct.pack(f"<{len(dw2)}I", *dw2)
    for k, v in cands.items():
        sc = text_score(v)
        flag = "  <<<" if sc > 0.6 else ""
        print(f"  {k:34s} score={sc:.3f}{flag}")

    # ---- where does the structure change? ---------------------------------
    print("\n=== 10_Prologue.dbs: high-3-byte family histogram over 64 KiB windows")
    for off in range(0, len(d0), 262144):
        win = d0[off:off + 262144]
        fam = collections.Counter(win[i + 1:i + 4] for i in range(0, len(win) - 3, 4))
        print(f"  @{off:>9d}: {[(k.hex(), c) for k, c in fam.most_common(3)]}")


if __name__ == "__main__":
    main()
