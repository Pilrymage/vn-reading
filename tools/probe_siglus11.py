#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Debug helper: with the voted element, find element[4] and dump a real scene header."""
from __future__ import annotations

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_siglus as S  # noqa: E402
from engine_siglus_key import blobs_masked, validate_scene_header  # noqa: E402

CHS = [0xDD, 0xE0, 0x2E, 0xF6, None, 0x30, 0xEF, 0x64, 0x07, 0x8B, 0x19, 0xA8, 0x4E, 0xD3, 0xBB, 0x14]
ZH = [0xCC, 0xCF, 0x57, 0xC8, None, 0x92, 0x14, 0x90, 0x48, 0xA9, 0xB7, 0x06, 0x88, 0xD3, 0x15, 0x60]


def decode(masked: bytes, el: list[int]) -> bytes:
    # `blobs_masked` already removed SCENE_KEY, so only the element cycle is left.
    return S.lzss_unpack(S.xor_cycle_fast(masked, bytes(el)))


def main() -> None:
    for path, el in ((r"D:\siglus_work\Scene.chs", CHS), (r"D:\siglus_work\SceneZH.pck", ZH)):
        pk = S.open_pack(path)
        allm = blobs_masked(pk)
        order = sorted(range(len(allm)), key=lambda i: len(allm[i]))
        print(f"\n=== {Path(path).name}  blobs={len(allm)} smallest={len(allm[order[0]])}")
        for v4 in range(256):
            cand = list(el)
            cand[4] = v4
            hits = 0
            for i in order[:6]:
                try:
                    d = decode(allm[i], cand)
                except Exception:
                    continue
                if len(d) >= 132 and struct.unpack_from("<i", d, 0)[0] == 132:
                    hits += 1
            if hits >= 3:
                print(f"  el[4]={v4:#04x} decodes {hits}/6 small scenes to header_size=132")
        # dump the first header for the best guess
        for v4 in range(256):
            cand = list(el)
            cand[4] = v4
            try:
                d = decode(allm[order[0]], cand)
            except Exception:
                continue
            if len(d) >= 132 and struct.unpack_from("<i", d, 0)[0] == 132:
                h = [struct.unpack_from("<i", d, i * 4)[0] for i in range(33)]
                print(f"  HEADER with el[4]={v4:#04x} org={len(d)}: {h}")
                txt = d[h[3] + h[4] * 8:]
                print(f"  header tail: {txt[:32].hex(' ')}")
                break


if __name__ == "__main__":
    main()
