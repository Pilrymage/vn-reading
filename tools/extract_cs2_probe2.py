#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Last-resort variant sweep for encrypted KIF entry tables + WSC probe."""
from __future__ import annotations

import collections
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from Crypto.Cipher import Blowfish  # noqa: E402
from extract_cs2_crack import MT19937, gen_toc_seed  # noqa: E402

NAME_LEN, ENTRY = 64, 72


def tables(path: Path):
    raw = path.read_bytes()
    count = struct.unpack_from("<I", raw, 4)[0]
    ents = []
    for i in range(count):
        o = 8 + i * ENTRY
        nm = raw[o:o + NAME_LEN].split(b"\x00")[0]
        a, b = struct.unpack_from("<II", raw, o + NAME_LEN)
        ents.append((nm, a, b))
    return len(raw), ents


def sweep(path: Path, vcode: str) -> None:
    size, ents = tables(path)
    a0, b0 = ents[0][1], ents[0][2]
    want = (8 + len(ents) * ENTRY) & 0xFFFFFFFF
    keys: dict[str, bytes] = {
        "le4(off)": struct.pack("<I", a0), "le4(len)": struct.pack("<I", b0),
        "be4(off)": struct.pack(">I", a0), "be4(len)": struct.pack(">I", b0),
        "ascii(vcode)": vcode.encode(),
        "le4(toc)": struct.pack("<I", gen_toc_seed(vcode)),
    }
    for mtv in ("991029", "980409", "modern"):
        for label, seed in (("len", b0), ("off", a0), ("toc", gen_toc_seed(vcode))):
            mt = MT19937(mtv)
            mt.set_seed(seed)
            keys[f"le4(MT-{label}-{mtv})"] = struct.pack("<I", mt.gen())
    print(f"\n{path.name}: count={len(ents)} size={size} want_entry1_off={want:#x}")
    hits = 0
    for kname, key in keys.items():
        try:
            bf = Blowfish.new(key, Blowfish.MODE_ECB)
        except ValueError:
            continue
        for mode in ("a+i", "a", "a-i", "b+i"):
            good = 0
            for i in range(1, len(ents)):
                _nm, a, b = ents[i]
                pa, pb = a, b
                if mode == "a+i":
                    pa = (a + i) & 0xFFFFFFFF
                elif mode == "a-i":
                    pa = (a - i) & 0xFFFFFFFF
                elif mode == "b+i":
                    pb = (b + i) & 0xFFFFFFFF
                pt = bf.decrypt(struct.pack("<II", pa, pb))
                o, ln = struct.unpack("<II", pt)
                if 0 < o < size and 0 < ln <= size and o + ln <= size:
                    good += 1
            if good > len(ents) // 2:
                print(f"  HIT {kname} {mode} key={key.hex()} good={good}/{len(ents)-1}")
                hits += 1
    print(f"  hits={hits} (0 = still locked)")


def wsc(path: Path) -> None:
    raw = path.read_bytes()
    print(f"\n{path.name}: size={len(raw)} magic={raw[4:8]!r} hdr={raw[:16].hex()}")
    print(f"  dwords: {struct.unpack_from('<8I', raw, 0)}")
    # guess: u32 ver, 'WSC\0', u32 count, u32 hdrlen, then count * (char[8] name + u32 off)
    for entlen in (12, 16, 20):
        cnt_ok = []
        for start in (12, 16):
            cnt = struct.unpack_from("<I", raw, 0)[0]
            pass
        break
    # dump a text window: look for CP932/GBK readable runs in the middle
    for off in (0x1000, 0x10000, 0x100000):
        blob = raw[off:off + 160]
        for enc in ("gbk", "cp932"):
            t = blob.decode(enc, "replace")
            print(f"  @{off:#x} {enc}: {t[:120]!r}")


def main() -> None:
    if sys.argv[1] == "kif":
        vcode = sys.argv[2]
        for a in sys.argv[3:]:
            sweep(Path(a), vcode)
    elif sys.argv[1] == "wsc":
        for a in sys.argv[2:]:
            wsc(Path(a))


if __name__ == "__main__":
    main()
