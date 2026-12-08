#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Decode the `CSTL` entries that live next to the `CatScene` ones in Newton's
`scene.int`.

`CSTL` is the localisation overlay: the pristine `CatScene` blobs keep the
Japanese cp932 script, and each `CSTL` blob carries the same scene's strings
translated (UTF-8 Chinese) keyed by language tag (`cn` / `jp`).

Layout being pinned down here:
    "CSTL" + u32(0) + u8 nlang? + [u8 len + tag]*  + ...
"""
from __future__ import annotations

import collections
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_cs2_newton as E  # noqa: E402

CJK = range(0x4E00, 0xA000)


def load(p: Path):
    _raw, ents = E.read_kif(p)
    dec, filekey, seed = E.decrypt_table(p, ents)
    blobs = []
    with p.open("rb") as fh:
        for e in dec[1:]:
            if not e["ok"]:
                continue
            fh.seek(e["off"])
            blobs.append((e, E.decrypt_data(fh.read(e["len"]), filekey)))
    return dec, filekey, blobs


def main() -> None:
    p = Path(sys.argv[1]) if len(sys.argv) > 1 else E.GAME / "scene.int"
    dec, filekey, blobs = load(p)
    cstl = [(e, b) for e, b in blobs if b[:4] == b"CSTL"]
    print(f"CSTL entries: {len(cstl)}  sizes {min(len(b) for _,b in cstl)}..{max(len(b) for _,b in cstl)}")

    # print full hexdump of a few, plus ascii gutter
    for e, b in cstl[:3]:
        print(f"\n=== entry#{e['i']} len={len(b)}")
        for off in range(0, min(len(b), 192), 16):
            chunk = b[off:off+16]
            asc = "".join(chr(c) if 32 <= c < 127 else "." for c in chunk)
            print(f"  {off:04x}  {chunk.hex(' '):<47}  {asc}")

    # structural guesswork: how many 02-len-tag triples right after magic
    print("\n--- header word survey")
    hdr = collections.Counter()
    for e, b in cstl:
        if len(b) >= 16:
            hdr[b[4:16]] += 1
    for k, v in hdr.most_common(10):
        print(f"   {k.hex(' ')}  x{v}")

    # count UTF-8 chinese chars overall vs cp932
    def utf8_runs(buf: bytes) -> tuple[int, int]:
        n = ok = 0
        i = 0
        while i < len(buf):
            if buf[i] >= 0xC0:
                for ln in (3, 4, 2):
                    try:
                        s = buf[i:i + ln].decode("utf-8")
                    except UnicodeDecodeError:
                        continue
                    if len(s) == 1:
                        n += 1
                        ok += 1
                        i += ln
                        break
                else:
                    n += 1
                    i += 1
            else:
                i += 1
        return ok, n
    tot = sum(utf8_runs(b) [0] for _, b in cstl)
    print(f"\nvalid UTF-8 multibyte chars across all CSTL: {tot}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
