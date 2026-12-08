#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe Siglus `Scene.pck` using the layout from xmoezzz/siglus_rs
(crates/siglus_key_recovery/src/lib.rs, `S_tnm_pack_scn_header`):

  header_size      = u32 @ 0        == 23*4 (92), else not this format
  index_list_ofs   = u32 @ 17*4
  index_cnt        = u32 @ 18*4
  data_list_ofs    = u32 @ 19*4
  data_cnt         = u32 @ 20*4     (== index_cnt)
  exe_angou_mod    = u32 @ 21*4     (0 => blobs are stored clear)
  orig_src_hdr_sz  = u32 @ 22*4

  index entry (8 bytes): u32 rel_ofs, u32 size  -> blob at data_list_ofs+rel_ofs
  blob: if encrypted, XOR with SCENE_KEY[i & 0xff]; then 8-byte [arc_size,
        org_size] header, then Siglus LZSS (flag byte + 8 tokens).
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

TARGETS = [
    r"F:\Galgame\_extract\087-Angel Beats! First Beat\Angel Beats! -1st beat- v1.03\Scene.chs",
    r"F:\Galgame\_extract\091-Summer Pockets\Summer Pockets\SceneZH.pck",
]

NAMES = [
    "header_size", "f01", "f02", "f03", "f04", "f05", "f06", "f07", "f08",
    "f09", "f10", "f11", "f12", "f13", "f14", "f15", "f16",
    "index_list_ofs", "index_cnt", "data_list_ofs", "data_cnt",
    "exe_angou_mod", "orig_src_hdr_sz",
]


def u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def hexdump(b, off, n, base=0):
    out = []
    for i in range(0, n, 16):
        row = b[off + i:off + i + 16]
        if not row:
            break
        hx = " ".join(f"{x:02x}" for x in row)
        asc = "".join(chr(x) if 32 <= x < 127 else "." for x in row)
        out.append(f"   {base + off + i:08x}  {hx:<47}  {asc}")
    return "\n".join(out)


def probe(path, out):
    b = Path(path).read_bytes()
    p = lambda *a: print(*a, file=out)
    p(f"\n{'=' * 74}\n=== {Path(path).name}  {len(b):,} bytes ===")
    p(hexdump(b, 0, 0x60))

    p("\n-- header as 23 u32 --")
    f = [u32(b, i * 4) for i in range(23)]
    for i, (n, v) in enumerate(zip(NAMES, f)):
        p(f"   [{i:2d}] {n:<17} {v:>12}  0x{v:08x}")

    hdr = f[0]
    idx_ofs, idx_cnt, dat_ofs, dat_cnt = f[17], f[18], f[19], f[20]
    p(f"\n   header_size={hdr} (want 92)   index_cnt={idx_cnt}  data_cnt={dat_cnt}")
    p(f"   index area {idx_ofs:#x}..{idx_ofs + idx_cnt * 8:#x}   data area from {dat_ofs:#x}")
    if hdr != 92 or idx_cnt != dat_cnt or idx_cnt == 0:
        p("   !! header does not match S_tnm_pack_scn_header")
        return

    p("\n-- first 12 index entries (rel, size, abs) --")
    entries = []
    for i in range(idx_cnt):
        rel, size = u32(b, idx_ofs + i * 8), u32(b, idx_ofs + i * 8 + 4)
        entries.append((rel, size))
        if i < 12:
            p(f"   [{i:3d}] rel={rel:>9} size={size:>9} abs={dat_ofs + rel:#x}..{dat_ofs + rel + size:#x}")
    tot = sum(s for _, s in entries)
    p(f"\n   entries={len(entries)}  sum(size)={tot:,}  data_ofs+? end={dat_ofs + sum(r for r, _ in entries):#x}")
    p(f"   file-end-relative: data_ofs+last_end={(dat_ofs + entries[-1][0] + entries[-1][1]):#x} vs len={len(b):#x}")

    p("\n-- first 6 blobs: 48 raw bytes --")
    for i in range(min(6, len(entries))):
        rel, size = entries[i]
        s = dat_ofs + rel
        p(f"   blob[{i}] @{s:#x} size={size}")
        p(hexdump(b, s, 48))


if __name__ == "__main__":
    dest = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(r"D:\github\vn-reading\out\_ref\siglus_probe4.txt")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("w", encoding="utf-8") as fh:
        for t in TARGETS:
            probe(t, fh)
    print("wrote", dest)
