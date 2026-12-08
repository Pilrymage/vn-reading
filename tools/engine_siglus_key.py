#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Recover the per-title 16-byte angou element and decode the whole Scene pack.

Method (all evidence is byte level):
  1. `arc_size == index size` for every scene  ->  element[0:4] exact
     (`element = masked[0:4] ^ arc_size`, `masked = chunk ^ SCENE_KEY`).
  2. For every source position `j < 256` take the majority value of `masked[j]`
     over all scenes.  The Siglus scene header is full of zero high bytes, so at
     the positions where the plaintext is 0 the majority value *is* the element
     byte.  Positions that disagree by a constant (e.g. j=9 -> 0x0F while
     j=41/57/73/89 -> 0x8B) reveal a constant plaintext of 0x84, not an error.
     Residue consensus over many positions therefore fixes element[5..15].
  3. element[4] (org_size low byte) and element[8] (LZSS flag byte) stay free;
     both are resolved by decoding and requiring `header_size == 132`.
"""
from __future__ import annotations

import collections
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_siglus as S  # noqa: E402

SCN_HDR = 33 * 4
PROBE_LEN = 256


def blobs_masked(pk: S.Pack, limit: int | None = None) -> list[bytes]:
    h = pk.header
    idx = S.read_index_list(pk.buf, h.scn_data_index_list_ofs, h.scn_data_index_cnt)
    out = []
    for off, size in idx:
        if size <= 0:
            continue
        st = h.scn_data_list_ofs + off
        chunk = pk.buf[st:st + size]
        if limit:
            chunk = chunk[:limit]
        out.append(S.xor_cycle_fast(chunk, S.SCENE_KEY))
    return out


def vote_element(masked: list[bytes]) -> tuple[list[int | None], list[list[tuple[int, int, int]]]]:
    """Return element bytes guessable from majority votes plus the raw vote table."""
    n = len(masked)
    dom: list[tuple[int, int]] = []          # (majority value, per-cent)
    for j in range(PROBE_LEN):
        cnt = collections.Counter(m[j] for m in masked)
        v, c = cnt.most_common(1)[0]
        dom.append((v, int(100 * c / n)))
    el: list[int | None] = [None] * 16
    support: list[list[tuple[int, int, int]]] = []
    for res in range(16):
        cand = collections.Counter()
        for j in range(res, PROBE_LEN, 16):
            if dom[j][1] >= 15:
                cand[dom[j][0]] += 1
        support.append(sorted(((v, c) for v, c in cand.items()), key=lambda t: -t[1]))
        if cand:
            el[res] = cand.most_common(1)[0][0]
    return el, support


def validate_scene_header(d: bytes) -> tuple[bool, list[int]]:
    if len(d) < SCN_HDR:
        return False, []
    h = [struct.unpack_from("<i", d, i * 4)[0] for i in range(33)]
    if h[0] != SCN_HDR:
        return False, h
    org = len(d)
    ok = True
    for i in range(1, 33, 1):
        if abs(h[i]) > org:
            ok = False
    if h[4] != h[6]:                 # str_index_cnt == str_cnt
        ok = False
    for ofs, cnt, step in ((3, 4, 8), (5, 6, 2), (7, 8, 4), (9, 10, 4), (11, 12, 8),
                           (13, 14, 8), (15, 16, 4), (17, 18, 4), (19, 20, 4),
                           (21, 22, 8), (23, 24, 4), (25, 26, 8), (27, 28, 4),
                           (29, 30, 4), (31, 32, 4)):
        if h[ofs] < 0 or h[cnt] < 0 or h[ofs] + h[cnt] * step > org:
            ok = False
    return ok, h


def decode_scene(masked: bytes, el: list[int]) -> bytes:
    keystream = bytes(S.SCENE_KEY[j] ^ el[j % 16] for j in range(256))
    plain = S.xor_cycle_fast(masked, keystream)
    return S.lzss_unpack(plain)


def solve(path: str, probe=PROBE_LEN) -> tuple[list[int], dict]:
    pk = S.open_pack(path)
    allm = blobs_masked(pk)
    small = sorted(allm, key=len)[:6]
    el, support = vote_element([m[:probe] for m in allm])
    # element[0:4] is exact from arc_size
    ks = {bytes(a ^ b for a, b in zip(m[0:4], struct.pack("<I", len(m)))) for m in allm}
    if len(ks) == 1:
        exact = bytes(a ^ b for a, b in zip(ks.pop(), S.SCENE_KEY[0:4]))
        for i in range(4):
            el[i] = exact[i]
    report = {"votes": support, "scenes": len(allm)}
    # element[4]: 256 options, keep the one that makes org_size plausible everywhere
    ok4 = []
    for v4 in range(256):
        cand = list(el)
        cand[4] = v4
        good = 0
        for m in allm:
            org = struct.unpack("<I", bytes(a ^ b for a, b in zip(m[4:8], cand[4:8])))[0]
            if SCN_HDR <= org <= max(SCN_HDR, len(m) * 20):
                good += 1
        ok4.append((good, v4))
    ok4.sort(reverse=True)
    report["org_byte_candidates"] = ok4[:6]
    el[4] = ok4[0][1]
    # element[8]: 256 options, keep the ones that decode a small scene to a valid header
    good8 = []
    for v8 in range(256):
        cand = list(el)
        cand[8] = v8
        hits = 0
        for m in small:
            try:
                d = decode_scene(m, cand)
            except Exception:
                continue
            ok, _ = validate_scene_header(d)
            hits += ok
        if hits:
            good8.append((hits, v8))
    good8.sort(reverse=True)
    report["flag_byte_candidates"] = good8[:6]
    if good8:
        el[8] = good8[0][1]
    return el, report


def main() -> None:
    for path in (r"D:\siglus_work\Scene.chs", r"D:\siglus_work\SceneZH.pck"):
        print(f"\n=== {Path(path).name}")
        el, rep = solve(path)
        print("  element =", " ".join("??" if v is None else f"{v:02X}" for v in el))
        print("  org byte candidates  :", rep["org_byte_candidates"])
        print("  flag byte candidates :", rep["flag_byte_candidates"])
        for res, sup in enumerate(rep["votes"]):
            if sup:
                print(f"   res {res:2d} support {sup[:4]}")


if __name__ == "__main__":
    main()
