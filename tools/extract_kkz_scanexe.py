#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Chunked scanner for a big PE: where does the Chinese payload live?

The 樱空汉化组 patch for 9-nine-はるいろ is just `nine_haruiro_CHS.exe` (45.7 MB,
vs 4.4 MB for the retail exe) plus a video pack, so the 41 MB of extra bytes has
to carry the translated scripts.  This walks the file once, in 2 MB chunks, and
reports magic offsets + per-chunk CJK density for the three plausible encodings.
"""
from __future__ import annotations

import re
import sys
import time
from pathlib import Path

CHUNK = 2 << 20
MAGICS = {
    "XP3": b"XP3\r\n \n\x1a\x8b\x67\x01",
    "PSB": b"PSB\x00",
    "TJS2100": b"TJS2100",
    "ZIP": b"PK\x03\x04",
    "zlib78da": b"\x78\xda",
}
_CJK = re.compile(r"[\u3400-\u9fff]")
_KANA = re.compile(r"[\u3040-\u30ff]")


def main(argv: list[str]) -> int:
    path = Path(argv[1])
    out = Path(argv[2]) if len(argv) > 2 else None
    size = path.stat().st_size
    print(f"{path.name}  {size} bytes", flush=True)
    hits: dict[str, list[int]] = {k: [] for k in MAGICS}
    rows = []
    t0 = time.time()
    carry = b""
    with open(path, "rb") as f:
        off = 0
        while off < size:
            chunk = f.read(CHUNK)
            if not chunk:
                break
            buf = carry + chunk
            for name, magic in MAGICS.items():
                if name == "zlib78da":
                    continue
                start = 0
                while True:
                    i = buf.find(magic, start)
                    if i < 0:
                        break
                    hits[name].append(off - len(carry) + i)
                    start = i + 1
                    if len(hits[name]) > 32:
                        break
            u16 = buf.decode("utf-16-le", "ignore")
            cjk16 = len(_CJK.findall(u16))
            kana16 = len(_KANA.findall(u16))
            u8 = buf.decode("utf-8", "ignore")
            cjk8 = len(_CJK.findall(u8))
            rows.append((off, cjk16, kana16, cjk8))
            print(
                f"  @{off/1e6:7.1f}MB  utf16 cjk={cjk16:6d} kana={kana16:6d}   utf8 cjk={cjk8:6d}"
                f"   ({time.time()-t0:.0f}s)",
                flush=True,
            )
            carry = chunk[-64:]
            off += len(chunk)
    print("\nmagic hits:", flush=True)
    for name, offs in hits.items():
        if name == "zlib78da":
            continue
        print(f"  {name}: {len(offs)} -> {[hex(o) for o in offs[:8]]}", flush=True)
    if out:
        out.write_text(repr(rows), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
