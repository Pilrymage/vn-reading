#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Bootstrap the per-title 16-byte angou element for both Scene packs.

Model (confirmed by bytes, see report):
    scene chunk plaintext  = chunk XOR (SCENE_KEY[j] XOR element[j % 16])
    gameexe body plaintext = body  XOR (GAMEEXE_KEY[j] XOR element[j % 16])

Stage 1  element[0:4]  : `arc_size == index size` for every scene -> exact.
Stage 2  element[4:8]  : enumerate the org size of the *shortest* blob, keep the
                         4-byte tuples that make the 8 shortest blobs plus the
                         Gameexe land in `[132, max_lz_bound]` (Gameexe: even).
Stage 3  element[9..12] : the first LZSS flag group is forced (literal 0x84,
                         literal 0x00, distance-1 backref token 0x0010..0x0013),
                         so K9/K10/K12 are exact and K11 has four options.
Stage 4  element[8]     : first flag byte has bits 0..6 = 1,1,0,1,1,1,1 and an
                         unknown bit 7 -> two options.
Stage 5  element[13..15]: breadth-first search over the header dwords, keeping
                         only states whose decoded `S_tnm_scn_header` fields obey
                         the pack's offset relations.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_siglus as S  # noqa: E402
from probe_siglus8 import GAMEEXE_KEY  # noqa: F401,E402

SCN_HDR = 33 * 4
MAX_REASONABLE = 512 * 1024 * 1024


def max_lz_bound(n: int) -> int:
    """Loose upper bound: every 2 src bytes can emit at most 17 output bytes."""
    if n < 10:
        return 0
    return (n - 8) * 9 + 17


def blob_list(pk: S.Pack) -> list[tuple[int, bytes]]:
    h = pk.header
    idx = S.read_index_list(pk.buf, h.scn_data_index_list_ofs, h.scn_data_index_cnt)
    out = []
    for i, (off, size) in enumerate(idx):
        if size <= 0:
            continue
        st = h.scn_data_list_ofs + off
        out.append((i, S.xor_cycle_fast(pk.buf[st:st + size], S.SCENE_KEY)))
    return out


def gameexe_masked(path: str) -> tuple[bytes, int]:
    b = Path(path).read_bytes()
    _, mode = struct.unpack_from("<ii", b, 0)
    return S.xor_cycle_fast(b[8:], GAMEEXE_KEY), mode


def element_prefix(blobs: list[tuple[int, bytes]]) -> bytes:
    ks = {bytes(a ^ b for a, b in zip(m[0:4], struct.pack("<I", len(m)))) for _, m in blobs}
    assert len(ks) == 1, f"keystream prefix not unique: {len(ks)}"
    return bytes(a ^ b for a, b in zip(ks.pop(), S.SCENE_KEY[0:4]))


def element_org_bytes(blobs, gx: bytes, verbose=True) -> list[bytes]:
    order = sorted(blobs, key=lambda t: len(t[1]))[:8]
    seed_no, seed = order[0]
    hi = min(max_lz_bound(len(seed)), MAX_REASONABLE)
    if verbose:
        print(f"  seed scene {seed_no} = {len(seed)} B, org in [132, {hi}]"
              f"  ({hi - SCN_HDR + 1} candidates)")
    kept = []
    for org in range(SCN_HDR, hi + 1):
        t = bytes(a ^ b for a, b in zip(seed[4:8], struct.pack("<I", org)))
        ok = True
        for _, m in order[1:]:
            o = struct.unpack("<I", bytes(a ^ b for a, b in zip(m[4:8], t)))[0]
            if not (SCN_HDR <= o <= min(max_lz_bound(len(m)), MAX_REASONABLE)):
                ok = False
                break
        if ok:
            o = struct.unpack("<I", bytes(a ^ b for a, b in zip(gx[4:8], t)))[0]
            if not (2 <= o <= min(max_lz_bound(len(gx)), MAX_REASONABLE)) or o & 1:
                ok = False
        if ok:
            kept.append(t)
    if verbose:
        print(f"  surviving element[4:8] tuples: {len(kept)} -> {[k.hex(' ') for k in kept[:6]]}")
    return kept


def lzss_decode_symbolic(masked: bytes, key16: list[int | None], org_size: int,
                         want: int = SCN_HDR, max_states: int = 400000):
    """Decode `masked` (after SCENE_KEY) until `want` output bytes, branching on
    key bytes still marked None.  Returns a list of (key16, out) pairs."""
    out_states = []

    def kbyte(j: int):
        return key16[j & 15]

    states = [([*key16], bytearray(), 8)]
    for _ in range(max_states):
        if not states:
            break
        nxt = []
        for key, out, src in states:
            if len(out) >= want:
                out_states.append((key, bytes(out)))
                continue
            # decode one flag group
            if src >= len(masked):
                continue
            kb = key[src & 15]
            flags_options = [masked[src] ^ kb] if kb is not None else range(256)
            for flags in flags_options:
                st = _expand_group(masked, key, bytearray(out), src + 1, flags, want)
                nxt.extend(st)
                if len(nxt) > max_states:
                    break
            if len(nxt) > max_states:
                break
        # dedupe by (key tuple, out bytes)
        seen = set()
        states = []
        for key, out, src in nxt:
            sig = (tuple(key), bytes(out), src)
            if sig not in seen:
                seen.add(sig)
                states.append((key, out, src))
        if len(states) > max_states:
            states = states[:max_states]
    return out_states


def _expand_group(masked, key, out, src, flags, want):
    res = []
    stack = [(key, out, src, flags, 0)]
    while stack:
        key, out, src, fl, bit = stack.pop()
        if bit == 8 or len(out) >= want:
            res.append((key, out, src))
            continue
        if src >= len(masked):
            continue
        if fl & 1:
            # literal
            kb = key[src & 15]
            if kb is not None:
                out.append(masked[src] ^ kb)
                stack.append((key, out, src + 1, fl >> 1, bit + 1))
            else:
                for v in range(256):
                    k2 = list(key)
                    k2[src & 15] = masked[src] ^ v
                    stack.append((k2, bytearray(out) + bytes([v]), src + 1, fl >> 1, bit + 1))
        else:
            # back-reference: two src bytes
            lo = key[src & 15]
            hi = key[(src + 1) & 15]
            lo_opts = [masked[src] ^ lo] if lo is not None else range(256)
            for l in lo_opts:
                hi_opts = [masked[src + 1] ^ hi] if hi is not None else range(256)
                for h in hi_opts:
                    tok = l | (h << 8)
                    off = tok >> 4
                    ln = (tok & 0xF) + 2
                    if off == 0 or off > len(out):
                        continue
                    k2 = list(key)
                    if key[src & 15] is None:
                        k2[src & 15] = masked[src] ^ l
                    if key[(src + 1) & 15] is None:
                        k2[(src + 1) & 15] = masked[src + 1] ^ h
                    o2 = bytearray(out)
                    si = len(o2) - off
                    for _ in range(ln):
                        if len(o2) >= want:
                            break
                        o2.append(o2[si])
                        si += 1
                    stack.append((k2, o2, src + 2, fl >> 1, bit + 1))
        # keep the search bounded
        if len(res) > 5000:
            break
    return res


def main() -> None:
    for path, gx_path in ((r"D:\siglus_work\Scene.chs", r"D:\siglus_work\gameexe.dat"),
                          (r"D:\siglus_work\SceneZH.pck", r"D:\siglus_work\GameexeZH.dat")):
        pk = S.open_pack(path)
        blobs = blob_list(pk)
        print(f"\n=== {pk.path.name}: {len(blobs)} non-empty blobs")
        pre = element_prefix(blobs)
        print(f"  element[0:4] = {pre.hex(' ')}")
        gx, mode = gameexe_masked(gx_path)
        kept = element_org_bytes(blobs, gx)
        if not kept:
            print("  !! no org tuple survived")
            continue
        el = [None] * 16
        el[0:4] = list(pre)
        for i in range(4):
            el[4 + i] = kept[0][i]
        b0 = blobs[0][1]
        el[9] = b0[9] ^ 0x84
        el[10] = b0[10] ^ 0x00
        el[12] = b0[12] ^ 0x00
        el[11] = b0[11] ^ 0x10
        print("  element partial:", " ".join("??" if v is None else f"{v:02X}" for v in el))
        print("  masked[0:32]:", b0[0:32].hex(" "))


if __name__ == "__main__":
    main()
