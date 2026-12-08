#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Debug: full scene-0 decode walk-through with the voted element."""
from __future__ import annotations

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_siglus as S  # noqa: E402
from engine_siglus_key import blobs_masked  # noqa: E402

CHS = [0xDD, 0xE0, 0x2E, 0xF6, None, 0x30, 0xEF, 0x64, 0x07, 0x8B, 0x19, 0xA8, 0x4E, 0xD3, 0xBB, 0x14]
ZH = [0xCC, 0xCF, 0x57, 0xC8, None, 0x92, 0x14, 0x90, 0x48, 0xA9, 0xB7, 0x06, 0x88, 0xD3, 0x15, 0x60]


def plain(masked: bytes, el: list[int]) -> bytes:
    # `blobs_masked` already removed SCENE_KEY, so only the element cycle is left.
    return S.xor_cycle_fast(masked, bytes(el))


def lzss_raw(src: bytes, org_size: int) -> bytes:
    """Decode ignoring arc/org checks; stop at org_size or payload end."""
    arc_size = struct.unpack_from("<I", src, 0)[0]
    end = min(arc_size, len(src))
    out = bytearray()
    pos = 8
    while len(out) < org_size and pos < end:
        flags = src[pos]
        pos += 1
        for _ in range(8):
            if len(out) >= org_size or pos >= end:
                break
            if flags & 1:
                out.append(src[pos]); pos += 1
            else:
                if pos + 2 > end:
                    break
                tok = src[pos] | (src[pos + 1] << 8)
                pos += 2
                off, ln = tok >> 4, (tok & 0xF) + 2
                if off == 0 or off > len(out):
                    pos = end
                    break
                si = len(out) - off
                for _ in range(ln):
                    if len(out) >= org_size:
                        break
                    out.append(out[si]); si += 1
            flags >>= 1
    return bytes(out)


def main() -> None:
    for path, el in ((r"D:\siglus_work\Scene.chs", CHS), (r"D:\siglus_work\SceneZH.pck", ZH)):
        pk = S.open_pack(path)
        allm = blobs_masked(pk)
        m = allm[0]
        print(f"\n=== {Path(path).name} scene0 chunk={len(m)}")
        print("  masked[0:32]:", m[:32].hex(" "))
        ks = bytes(v if v is not None else 0 for v in el)
        p0 = S.xor_cycle_fast(m, ks)
        print("  plain[0:32] (el4=0):", p0[:32].hex(" "))
        print("  arc =", struct.unpack_from("<I", p0, 0)[0], " expect", len(m))
        org_hi = bytes([p0[5], p0[6], p0[7]])
        print("  org[1..3] =", org_hi.hex(" "), "-> org ~", hex(struct.unpack("<I", bytes([0]) + org_hi)[0]))
        for v4 in range(256):
            cand = list(el)
            cand[4] = v4
            p = plain(m, cand)
            org = struct.unpack_from("<I", p, 4)[0]
            if not (132 <= org <= 5_000_000):
                continue
            d = lzss_raw(p, org)
            head = struct.unpack_from("<i", d, 0)[0] if len(d) >= 4 else -1
            if len(d) == org and head == 132:
                h = [struct.unpack_from("<i", d, i * 4)[0] for i in range(33)]
                print(f"  *** el[4]={v4:#04x} org={org} header OK: {h}")
                return
            if head == 132:
                print(f"  el[4]={v4:#04x} org={org} got {len(d)} B, head={head} (len mismatch)")


if __name__ == "__main__":
    main()
