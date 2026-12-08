#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Ninth probe: recover the remaining `element[j % 16]` bytes by majority vote.

The 16-byte angou element is still unknown at three residues (13, 14, 15) plus a
2-way ambiguity at 8 and a 4-way one at 11.  A direct way to get them without a
symbolic solver: for every source position `j` in the first 256 bytes of each
chunk, collect `masked[j]` over *all* scenes.  Wherever the plaintext byte is
structurally constant — and the Siglus scene header is full of zero high bytes —
the plaintext is 0, so `element[j % 16] = majority(masked[j]) ^ SCENE_KEY[j]`.

Residues are then confirmed by requiring every position with the same `j % 16`
to vote for the same element byte.
"""
from __future__ import annotations

import collections
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_siglus as S  # noqa: E402


def masked_matrix(path: str, limit: int = 256):
    pk = S.open_pack(path)
    h = pk.header
    idx = S.read_index_list(pk.buf, h.scn_data_index_list_ofs, h.scn_data_index_cnt)
    rows = []
    for off, size in idx:
        if size < limit:
            continue
        st = h.scn_data_list_ofs + off
        rows.append(S.xor_cycle_fast(pk.buf[st:st + limit], S.SCENE_KEY[:limit]))
    return pk, rows


def vote(path: str) -> None:
    pk, rows = masked_matrix(path)
    print(f"\n=== {pk.path.name}  scenes={len(rows)}")
    best: dict[int, bytes] = {}
    per_res: dict[int, list[tuple[int, int, int]]] = collections.defaultdict(list)
    for j in range(256):
        cnt = collections.Counter(r[j] for r in rows)
        val, n = cnt.most_common(1)[0]
        frac = n / len(rows)
        per_res[j % 16].append((j, val, int(frac * 100)))
    for res in range(16):
        print(f"  res {res:2d}: " + "  ".join(
            f"{j}:{v:02x}({p}%)" for j, v, p in per_res[res][:8]))
    # element candidate from the strongest positions per residue
    print("  -- element bytes from strongest positions --")
    el = [None] * 16
    for res in range(16):
        cands = collections.Counter(v for _, v, p in per_res[res] if p >= 90)
        if cands:
            top = cands.most_common(3)
            vals = []
            for v, c in top:
                # masked ^ element = plaintext(0) => element = masked ^ SCENE_KEY? no:
                # plaintext = masked ^ element   =>  element = masked ^ plaintext(0)
                vals.append((v, c))
            print(f"    res {res:2d}: {vals}")
            el[res] = top[0][0]
    print("  element guess from votes:", " ".join("??" if v is None else f"{v:02X}" for v in el))


if __name__ == "__main__":
    for p in (r"D:\siglus_work\Scene.chs", r"D:\siglus_work\SceneZH.pck"):
        vote(p)
