#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Finish the Summer Pockets angou element by hill-climbing from the mode prior.

Whole-chunk residue voting gives a strong prior (element[0:4] it produces match
the exact bytes derived from `arc_size == index size`), and decoding with it
already yields a structurally sane scene header:

    132 | scn_ofs | scn_size | 132 | str_index_cnt | ... | str_cnt == str_index_cnt

but the LZSS stream desyncs after ~50 output bytes, so a few residues are still
wrong.  Scoring a candidate by how far the decode gets, and flipping one residue
at a time, converges without any 2^k enumeration.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_siglus as S  # noqa: E402
from probe_siglus_zh2 import residue_histograms  # noqa: E402

PATH = r"D:\siglus_work\SceneZH.pck"
MODE = bytes.fromhex("cccf57c86b921590932db71688571530")
WANT = 33 * 4


def score(blobs: list[bytes], el: bytes) -> tuple[int, int]:
    """(scenes with a valid 33-i32 header, total decoded prefix bytes)."""
    good = 0
    total = 0
    for m in blobs:
        d = S._decode_prefix(m, el, WANT)
        total += len(d)
        if len(d) >= WANT:
            org = struct.unpack("<I", bytes(a ^ b for a, b in zip(m[4:8], el[4:8])))[0]
            if S._header_ok(d, org):
                good += 1
    return good, total


def main() -> None:
    pk = S.open_pack(PATH)
    allb = S._masked_blobs(pk)
    blobs = sorted(allb, key=len)[:6] + sorted(allb, key=len, reverse=True)[:4]
    el = bytearray(MODE)
    g, t = score(blobs, bytes(el))
    print(f"start  {bytes(el).hex(' ')}  valid={g}/{len(blobs)} prefix={t}")
    best = (g, t)
    for round_no in range(6):
        improved = False
        for r in range(16):
            keep = el[r]
            local_best = (best[0], best[1], keep)
            for v in range(256):
                if v == keep:
                    continue
                el[r] = v
                g, t = score(blobs, bytes(el))
                if (g, t) > (local_best[0], local_best[1]):
                    local_best = (g, t, v)
            el[r] = local_best[2]
            if (local_best[0], local_best[1]) > best:
                best = (local_best[0], local_best[1])
                improved = True
                print(f"  round{round_no} res{r:2d} -> {local_best[2]:02X}  "
                      f"valid={best[0]}/{len(blobs)} prefix={best[1]}  {bytes(el).hex(' ')}")
                if best[0] == len(blobs):
                    break
        if best[0] == len(blobs):
            break
        if not improved:
            print("  no further single-byte improvement")
            break
    print("final element:", bytes(el).hex(" "))
    print("full-pack check:", score(allb, bytes(el)))


if __name__ == "__main__":
    main()
