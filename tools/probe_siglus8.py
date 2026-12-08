#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Eighth probe: pin the remaining bytes of the per-title 16-byte angou element.

Established so far (all from bytes, cross-checked):
  * scene chain keystream  `K[j] = SCENE_KEY[j] ^ element[j % 16]`
  * gameexe chain keystream `K[j] = GAMEEXE_KEY[j] ^ element[j % 16]`
  * `arc_size == index size` for every scene  ->  `K[0:4]` exact
  * GameexeZH.dat and SceneZH.pck agree on `element[0:4] = CC CF 57 CF...`  (same
    element for both resources, which is what the reference solver assumes)
  * the first LZSS flag group of a scene is forced: literal 0x84, literal 0x00,
    distance-1 backref (token 0x0010) -> `K[9]`, `K[10]`, `K[12]` exact,
    `K[11] ^= 0x0010..0x0013`

This probe runs the reference `bootstrap_org_size_keys` idea (enumerate the org
size of the shortest blob, keep only tuples that make *every* blob plausible) to
get `element[4:8]`, then reports the whole 16-byte element with the unknowns
marked.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_siglus as S  # noqa: E402

GAMEEXE_KEY = bytes([
    0xD8, 0x29, 0xB9, 0x16, 0x3D, 0x1A, 0x76, 0xD0, 0x87, 0x9B, 0x2D, 0x0C, 0x7B, 0xD1, 0xA9, 0x19,
    0x22, 0x9F, 0x91, 0x73, 0x6A, 0x35, 0xB1, 0x7E, 0xD1, 0xB5, 0xE7, 0xE6, 0xD5, 0xF5, 0x06, 0xD6,
    0xBA, 0xBF, 0xF3, 0x45, 0x3F, 0xF1, 0x61, 0xDD, 0x4C, 0x67, 0x6A, 0x6F, 0x74, 0xEC, 0x7A, 0x6F,
    0x26, 0x74, 0x0E, 0xDB, 0x27, 0x4C, 0xA5, 0xF1, 0x0E, 0x2D, 0x70, 0xC4, 0x40, 0x5D, 0x4F, 0xDA,
    0x9E, 0xC5, 0x49, 0x7B, 0xBD, 0xE8, 0xDF, 0xEE, 0xCA, 0xF4, 0x92, 0xDE, 0xE4, 0x76, 0x10, 0xDD,
    0x2A, 0x52, 0xDC, 0x73, 0x4E, 0x54, 0x8C, 0x30, 0x3D, 0x9A, 0xB2, 0x9B, 0xB8, 0x93, 0x29, 0x55,
    0xFA, 0x7A, 0xC9, 0xDA, 0x10, 0x97, 0xE5, 0xB6, 0x23, 0x02, 0xDD, 0x38, 0x4C, 0x9B, 0x1F, 0x9A,
    0xD5, 0x49, 0xE9, 0x34, 0x0F, 0x28, 0x2D, 0x1B, 0x52, 0x39, 0x5C, 0x36, 0x89, 0x56, 0xA7, 0x96,
    0x14, 0xBE, 0x2E, 0xC5, 0x3E, 0x08, 0x5F, 0x47, 0xA9, 0xDF, 0x88, 0x9F, 0xD4, 0xCC, 0x69, 0x1F,
    0x30, 0x9F, 0xE7, 0xCD, 0x80, 0x45, 0xF3, 0xE7, 0x2A, 0x1D, 0x16, 0xB2, 0xF1, 0x54, 0xC8, 0x6C,
    0x2B, 0x0D, 0xD4, 0x65, 0xF7, 0xE3, 0x36, 0xD4, 0xA5, 0x3B, 0xD1, 0x79, 0x4C, 0x54, 0xF0, 0x2A,
    0xB4, 0xB2, 0x56, 0x45, 0x2E, 0xAB, 0x7B, 0x88, 0xC5, 0xFA, 0x74, 0xAD, 0x03, 0xB8, 0x9E, 0xD5,
    0xF5, 0x6F, 0xDC, 0xFA, 0x44, 0x49, 0x31, 0xF6, 0x83, 0x32, 0xFF, 0xC2, 0xB1, 0xE9, 0xE1, 0x98,
    0x3D, 0x6F, 0x31, 0x0D, 0xAC, 0xB1, 0x08, 0x83, 0x9D, 0x0D, 0x10, 0xD1, 0x41, 0xF9, 0x00, 0xBA,
    0x1A, 0xCF, 0x13, 0x71, 0xE4, 0x86, 0x21, 0x2F, 0x23, 0x65, 0xC3, 0x45, 0xA0, 0xC3, 0x92, 0x48,
    0x9D, 0xEA, 0xDD, 0x31, 0x2C, 0xE9, 0xE2, 0x10, 0x22, 0xAA, 0xE1, 0xAD, 0x2C, 0xC4, 0x2D, 0x7F,
])

SCENE_HEADER_SIZE = 33 * 4
MAX_REASONABLE = 512 * 1024 * 1024


def max_lz_output_bound(comp_len: int) -> int:
    """Upper bound on the decompressed size of a Siglus LZSS stream."""
    if comp_len < 10:
        return 0
    rem = comp_len - 8
    rem -= 1                      # first flag byte
    if rem == 0:
        return 0
    rem -= 1                      # mandatory first literal
    out = 1
    slots = 7
    while slots > 0 and rem > 0:
        if rem >= 2:
            rem -= 2
            out += 17
        else:
            rem -= 1
            out += 1
        slots -= 1
    # remaining groups: 1 flag byte + 8 tokens
    while rem > 0:
        if rem < 1:
            break
        rem -= 1
        out += 0
        slots = 8
        while slots > 0 and rem > 0:
            if rem >= 2:
                rem -= 2
                out += 17
            else:
                rem -= 1
                out += 1
            slots -= 1
    return out


def masked_blobs(pk: S.Pack) -> list[bytes]:
    h = pk.header
    idx = S.read_index_list(pk.buf, h.scn_data_index_list_ofs, h.scn_data_index_cnt)
    out = []
    for off, size in idx:
        if size <= 0:
            continue
        st = h.scn_data_list_ofs + off
        out.append(S.xor_cycle_fast(pk.buf[st:st + size], S.SCENE_KEY))
    return out


def org_bootstrap(blobs: list[bytes], extra: list[bytes] | None = None) -> list[bytes]:
    seed = min(blobs, key=len)
    hi = min(max_lz_output_bound(len(seed)), MAX_REASONABLE)
    print(f"  shortest blob {len(seed)} B -> org in [{SCENE_HEADER_SIZE}, {hi}] "
          f"({hi - SCENE_HEADER_SIZE + 1} candidates)")
    tuples = []
    for org in range(SCENE_HEADER_SIZE, hi + 1):
        t = bytes(a ^ b for a, b in zip(seed[4:8], struct.pack("<I", org)))
        tuples.append(t)
    print(f"  tuples from seed: {len(tuples)}")

    def plausible(blob: bytes, t: bytes) -> bool:
        org = struct.unpack("<I", bytes(a ^ b for a, b in zip(blob[4:8], t)))[0]
        hi2 = min(max_lz_output_bound(len(blob)), MAX_REASONABLE)
        return SCENE_HEADER_SIZE <= org <= hi2

    kept = [t for t in tuples if all(plausible(b, t) for b in blobs)]
    print(f"  after all-blob filter: {len(kept)} -> {[k.hex(' ') for k in kept[:5]]}")
    if extra and kept:
        kept2 = []
        for t in kept:
            ok = True
            for g in extra:
                org = struct.unpack("<I", bytes(a ^ b for a, b in zip(g[4:8], t)))[0]
                hi2 = min(max_lz_output_bound(len(g)), MAX_REASONABLE)
                if not (2 <= org <= hi2 and org % 2 == 0):
                    ok = False
                    break
            if ok:
                kept2.append(t)
        print(f"  after gameexe filter: {len(kept2)} -> {[k.hex(' ') for k in kept2[:5]]}")
        return kept2
    return kept


def gameexe_masked(path: str) -> tuple[bytes, int]:
    b = Path(path).read_bytes()
    ver, mode = struct.unpack_from("<ii", b, 0)
    body = b[8:]
    m = S.xor_cycle_fast(body, GAMEEXE_KEY)
    return m, mode


def main() -> None:
    # 1. gameexe.chs has exe_angou_mode == 0 -> decryptable with GAMEEXE_KEY alone
    for f in (r"D:\siglus_work\misc\gameexe.chs",):
        m, mode = gameexe_masked(f)
        print(f"=== {Path(f).name} mode={mode}")
        try:
            d = S.lzss_unpack(m)
            print(f"  lzss ok {len(d)} B")
            for enc in ("cp932", "utf-16le", "gbk"):
                try:
                    t = d.decode(enc)
                except Exception:
                    continue
                ok = sum(1 for c in t[:800] if c.isprintable() or c in "\r\n\t")
                if ok > 700:
                    print(f"  {enc}: {t[:300]!r}")
                    break
        except Exception as exc:  # noqa: BLE001
            print("  lzss fail:", exc)

    # 2. org bootstrap for both scene packs
    for path, gx in ((r"D:\siglus_work\Scene.chs", r"D:\siglus_work\gameexe.dat"),
                     (r"D:\siglus_work\SceneZH.pck", r"D:\siglus_work\GameexeZH.dat")):
        pk = S.open_pack(path)
        blobs = masked_blobs(pk)
        print(f"\n=== {pk.path.name}: {len(blobs)} blobs")
        gm, mode = gameexe_masked(gx)
        kept = org_bootstrap(blobs, [gm])
        if kept:
            b0 = blobs[0]
            ks0 = bytes(a ^ b for a, b in zip(b0[0:4], struct.pack("<I", len(b0))))
            el = bytearray(b"\x00" * 16)
            el[0:4] = bytes(a ^ b for a, b in zip(ks0, S.SCENE_KEY[0:4]))
            el[4:8] = kept[0]
            # forced header-layout bytes
            el[9] = b0[9] ^ 0x84
            el[10] = b0[10] ^ 0x00
            el[12] = b0[12] ^ 0x00
            el[11] = b0[11] ^ 0x10
            el[13:16] = bytes([b0[13] ^ 0x84, b0[14], b0[15]])
            print(f"  element guess: {el.hex(' ')}")
            print(f"  masked[0:24]  : {b0[0:24].hex(' ')}")


if __name__ == "__main__":
    main()
