#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Seventh probe: cross-check the keystream model against Gameexe*.dat.

`Gameexe.dat` opens with `[i32 version][i32 exe_angou_mode]` in the clear; the rest
is XOR(stream key) + LZSS, so its `arc_size` must be `filesize - 8`.  That yields
the keystream prefix for the Gameexe chain the same way `arc_size == index size`
yields it for the Scene chain.  If the two prefixes agree, one per-title stream
key covers both resources (what `siglus_key_recovery` assumes).
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_siglus as S  # noqa: E402

FILES = [
    r"D:\siglus_work\misc\gameexe.chs",
    r"D:\siglus_work\gameexe.dat",
    r"D:\siglus_work\GameexeZH.dat",
    r"D:\siglus_work\misc\GameexeEN.dat",
]


def main() -> None:
    for f in FILES:
        p = Path(f)
        b = p.read_bytes()
        ver, mode = struct.unpack_from("<ii", b, 0)
        body = b[8:]
        arc = struct.unpack_from("<I", body, 0)[0]
        ks = bytes(a ^ c for a, c in zip(body[0:4], struct.pack("<I", len(body))))
        ks_sk = bytes(a ^ c for a, c in zip(ks, S.SCENE_KEY[0:4]))
        ks_gx = bytes(a ^ c for a, c in zip(ks, bytes([
            0xD8, 0x29, 0xB9, 0x16])))
        print(f"{p.name:<16} ver={ver} mode={mode} len={len(b)} "
              f"arc_as_is={arc} (expect {len(body)})")
        print(f"   keystream[0:4]={ks.hex(' ')}   ^SCENE_KEY={ks_sk.hex(' ')}"
              f"   ^GAMEEXE_KEY={ks_gx.hex(' ')}")
        # how much of the body decodes if we assume the Scene keystream prefix,
        # i.e. does the LZSS header make sense?
        for arc_guess in {len(body), arc}:
            print(f"   arc_guess={arc_guess} -> keystream={bytes(a ^ c for a, c in zip(body[0:4], struct.pack('<I', arc_guess))).hex(' ')}")


if __name__ == "__main__":
    main()
