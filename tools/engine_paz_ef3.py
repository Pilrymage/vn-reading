#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""ef_fd (天使の日曜日, CN patch) PAZ key experiments.

Facts from data/engine_trials/ef2.json:
  * scr_sc.paz: simple_key 0xAA, tag "ef_fd", toc_len 0x198
  * the unpacked exe copies 32 bytes from rva 0xbb150 into the PAZ object's
    index-key Array and 32 bytes from 0xbb290 into its data-key Array
    (`Array<byte>::set`, 0x13d43 / 0x13d5a)
  * the exe's Blowfish (init 0x1a32f, 0x1a4b8 = decryptBuf) uses the *stock*
    P/S tables (verified: identical to engine_paz_tables.BF_P/BF_S)

usage:  python tools/engine_paz_ef3.py list
        python tools/engine_paz_ef3.py sweep
        python tools/engine_paz_ef3.py toc <keyhex>
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from engine_paz import Blowfish  # noqa: E402

ROOT = Path(r"F:\Galgame\_extract\085-Ef A Fairy Tale of the Two")
IMG = HERE.parent / "out" / "085_ef" / "image.bin"
TOC_LEN = 0x198


def archives() -> list[Path]:
    out: list[Path] = []
    for d in ROOT.iterdir():
        if d.is_dir():
            out.extend(sorted(d.glob("*.paz")))
    return out


def hdr(path: Path) -> tuple[int, str, int, bytes]:
    raw = path.read_bytes()[:0x24]
    sk = raw[0x23]
    dec = bytes(b ^ sk for b in raw)
    return sk, dec[:32].split(b"\0")[0].decode("latin1"), struct.unpack_from("<I", dec, 0x20)[0], raw


def cmd_list() -> int:
    for p in archives():
        sk, tag, tl, _ = hdr(p)
        print("%-14s %10d sk=0x%02x tag=%-10r toc_len=0x%x" % (p.name, p.stat().st_size, sk, tag, tl))
    return 0


def swap8(pt: bytes) -> bytes:
    return b"".join(pt[i:i + 4][::-1] + pt[i + 4:i + 8][::-1] for i in range(0, len(pt), 8))


def score(pt: bytes) -> tuple[int, int]:
    cnt = struct.unpack_from("<I", pt, 0)[0]
    ok = 100 if 0 < cnt < 0x20000 else 0
    printable = sum(1 for c in pt[:128] if 32 <= c < 127 or c == 0)
    return ok + printable // 4, cnt


def cmd_sweep() -> int:
    paz = next(p for p in archives() if p.name == "scr_sc.paz")
    raw = paz.read_bytes()
    sk = raw[0x23]
    img = IMG.read_bytes()
    res = []
    for xorv in (sk, 0):
        toc = bytes(b ^ xorv for b in raw[0x24:0x24 + TOC_LEN])
        for slot in range(12):
            base = 0xBB150 + slot * 32
            if base + 32 > len(img):
                break
            k = img[base:base + 32]
            for knm, kk in (("raw", k), ("rev", k[::-1]),
                            ("u32rev", b"".join(k[i:i + 4][::-1] for i in range(0, 32, 4)))):
                bf = Blowfish(kk)
                for cnm, ct in (("id", toc), ("sw", swap8(toc))):
                    pt = bf.decrypt(ct)
                    s, cnt = score(pt)
                    res.append((s, slot, knm, cnm, xorv, cnt, pt[:32]))
    res.sort(reverse=True)
    for s, slot, knm, cnm, xorv, cnt, head in res[:8]:
        print("score=%3d slot=%d %-6s %-2s xor=0x%02x cnt=%08x %r" %
              (s, slot, knm, cnm, xorv, cnt, head))
    return 0


def cmd_toc(keyhex: str) -> int:
    paz = next(p for p in archives() if p.name == "scr_sc.paz")
    raw = paz.read_bytes()
    sk = raw[0x23]
    toc = bytes(b ^ sk for b in raw[0x24:0x24 + TOC_LEN])
    key = bytes.fromhex(keyhex)
    for cnm, ct in (("id", toc), ("sw", swap8(toc))):
        pt = Blowfish(key).decrypt(ct)
        s, cnt = score(pt)
        print("%-2s score=%3d cnt=%08x %r" % (cnm, s, cnt, pt[:64]))
    return 0


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 1
    if argv[0] == "list":
        return cmd_list()
    if argv[0] == "sweep":
        return cmd_sweep()
    if argv[0] == "toc":
        return cmd_toc(argv[1])
    print(__doc__)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
