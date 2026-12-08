#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Sixth probe: is the per-title `exe_angou_element` short enough to brute-force?

`siglus_key_recovery` models the scene keystream as `SCENE_KEY[j] ^ element[j % 16]`.
The first four keystream bytes are *known exactly* (they are `chunk[0:4] ^ arc_size`
and `arc_size == index size` for every scene of both packs), which pins
`element[0:4]`.  If the real element table is 1/2/4 bytes long — or if the 16-byte
array is only filled in its first four bytes in this build — then a period-1/2/4
key already decrypts the pack.  That costs nothing to test, so test it before
porting a solver.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_siglus as S  # noqa: E402


def keystream_prefix(pk: S.Pack) -> tuple[bytes, int]:
    h = pk.header
    idx = S.read_index_list(pk.buf, h.scn_data_index_list_ofs, h.scn_data_index_cnt)
    seen = set()
    for off, size in idx:
        if size <= 0:
            continue
        st = h.scn_data_list_ofs + off
        seen.add(bytes(a ^ b for a, b in zip(pk.buf[st:st + 4], struct.pack("<I", size))))
    if len(seen) != 1:
        raise SystemExit(f"{pk.path.name}: keystream prefix not unique: {seen}")
    return seen.pop(), len(idx)


def try_period(pk: S.Pack, el: bytes, period: int, n_scenes: int = 3) -> None:
    key = bytes(S.SCENE_KEY[j] ^ el[j % period] for j in range(256))
    h = pk.header
    idx = S.read_index_list(pk.buf, h.scn_data_index_list_ofs, h.scn_data_index_cnt)
    ok = 0
    first = None
    for i in range(min(n_scenes, len(idx))):
        off, size = idx[i]
        if size <= 0:
            continue
        st = h.scn_data_list_ofs + off
        chunk = S.xor_cycle_fast(pk.buf[st:st + size], key)
        arc, org = struct.unpack_from("<II", chunk, 0)
        try:
            d = S.lzss_unpack(chunk)
        except Exception as exc:  # noqa: BLE001
            print(f"  period={period} scene {i}: FAIL {exc} (arc={arc} org={org})")
            continue
        hdr = S.parse_scene_header(d)
        print(f"  period={period} scene {i}: decoded {len(d)} B  header_size={hdr.raw[0]}"
              f"  ok={hdr.ok}  head={d[:12].hex(' ')}")
        ok += hdr.ok
        first = first or d
    if ok:
        print(f"  ==> period {period} WORKS ({ok}/{min(n_scenes, len(idx))})")
        return first
    return None


def main() -> None:
    for path in (r"D:\siglus_work\Scene.chs", r"D:\siglus_work\SceneZH.pck"):
        pk = S.open_pack(path)
        ks, n = keystream_prefix(pk)
        el = bytes(a ^ b for a, b in zip(ks, S.SCENE_KEY[0:4]))
        print(f"=== {pk.path.name} scenes={n} keystream[0:4]={ks.hex(' ')} element[0:4]={el.hex(' ')}")
        for period in (1, 2, 4):
            try_period(pk, el, period)


if __name__ == "__main__":
    main()
