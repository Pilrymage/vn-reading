#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Bounded search for the Summer Pockets (`SceneZH.pck`) angou element.

`SceneZH.pck` pins only `element[0:4]` (= CC CF 57 C8, cross-checked against
`GameexeZH.dat`, which uses the same element through the GAMEEXE_KEY chain).  The
majority vote over source positions is much weaker here than for Angel Beats
(1-3 supporting positions instead of 8-12), so this script searches the small
candidate sets the vote does support, with the forced first-flag-group layout
pinning element[9], element[10], element[12] exactly and element[11] to four
values.
"""
from __future__ import annotations

import collections
import struct
import sys
from itertools import product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_siglus as S  # noqa: E402

PATH = r"D:\siglus_work\SceneZH.pck"
GX = r"D:\siglus_work\GameexeZH.dat"


def main() -> None:
    pk = S.open_pack(PATH)
    blobs = S._masked_blobs(pk)
    print(f"blobs={len(blobs)}")
    # element[0:4] from arc_size
    prefs = {bytes(a ^ b for a, b in zip(m[0:4], struct.pack("<I", len(m)))) for m in blobs}
    assert len(prefs) == 1
    el = [None] * 16
    el[0:4] = list(prefs.pop())
    print("element[0:4] =", bytes(el[0:4]).hex(" "))

    # forced first-flag-group layout, taken from the *most common* masked prefix
    mode = collections.Counter(m[9:13] for m in blobs).most_common(1)[0][0]
    m0 = mode
    el[9] = m0[0] ^ 0x84
    el[10] = m0[1] ^ 0x00
    el[12] = m0[3] ^ 0x00
    el[11] = m0[2] ^ 0x10
    print(f"forced: el9={el[9]:02X} el10={el[10]:02X} el12={el[12]:02X} "
          f"el11 in {[m0[2] ^ v for v in (0x10, 0x11, 0x12, 0x13)]}")

    # vote candidates for the rest
    cands: dict[int, list[int]] = {}
    for res in range(4, 16):
        if el[res] is not None:
            cands[res] = [el[res]]
            continue
        votes = collections.Counter()
        for j in range(res, 512, 16):
            cnt = collections.Counter(m[j] for m in blobs if len(m) > j)
            if not cnt:
                continue
            v, c = cnt.most_common(1)[0]
            if c / len(blobs) >= 0.12:
                votes[v] += 1
        cands[res] = [v for v, _ in votes.most_common(4)] or [0]
    cands[11] = [m0[2] ^ v for v in (0x10, 0x11, 0x12, 0x13)]
    cands[8] = []                                    # derived from the flag constraint
    for free in (4,):
        cands[free] = list(range(256))

    trials = sorted(blobs, key=len, reverse=True)[:2] + sorted(blobs, key=len)[:2]
    trials = [t[:8192] for t in trials]
    print("candidate counts:", {r: len(cands[r]) for r in sorted(cands)})

    flag_base = mode[0]      # masked[8] is not constant; use per-blob values instead
    order = [4, 5, 6, 7, 13, 14, 15]
    total = 1
    for r in order:
        total *= len(cands[r])
    print(f"search space {total} x 32 flags x 4 el11")

    def test(key: bytes) -> int:
        ok = 0
        for m in trials:
            org = struct.unpack("<I", bytes(a ^ b for a, b in zip(m[4:8], key[4:8])))[0]
            if _ok(S._decode_prefix(m, key), org):
                ok += 1
        return ok

    best = (0, None)
    checked = 0
    for combo in product(*(cands[r] for r in order)):
        base = list(el)
        for r, v in zip(order, combo):
            base[r] = v
        for v11 in cands[11]:
            base[11] = v11
            for v8 in range(256):
                if (v8 & 7) != 3:
                    continue
                base[8] = v8
                key = bytes(base)
                checked += 1
                n = test(key)
                if n > best[0]:
                    best = (n, key)
                    print(f"  {n}/{len(trials)} {key.hex(' ')}")
                    if n == len(trials):
                        print("FOUND", key.hex(" "))
                        return
        if checked > 6_000_000:
            print("budget exhausted")
            break
    print("best:", best[0], best[1].hex(" ") if best[1] else None)


def _ok(d: bytes, org: int) -> bool:
    return S._header_ok(d, org)


if __name__ == "__main__":
    main()
