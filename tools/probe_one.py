#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""ONE: is the script inside the Chinese-patched engine exe?

Root `Seen.txt` opens with the ASCII magic `Reallive`, which is not the standard
`(offset, length)` table rlvm reads, and no `PACL` container exists in the
install. So before declaring the title dead, check whether the 19 MB
`reallive_CN.exe` carries the script itself.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(r"F:\Galgame\_extract\096-One To the Radiant Season") / "[980626][Tactics] ONE ～輝く季節へ～ 通常版"


def runs(blob: bytes, enc: str, pred, min_len: int) -> list[tuple[int, str]]:
    s = blob.decode(enc, "replace")
    out, cur, start = [], [], 0
    for i, c in enumerate(s):
        if pred(c):
            if not cur:
                start = i
            cur.append(c)
        else:
            if len(cur) >= min_len:
                out.append((start, "".join(cur)))
            cur = []
    if len(cur) >= min_len:
        out.append((start, "".join(cur)))
    return out


def main() -> None:
    seen = ROOT / "Seen.txt"
    b = seen.read_bytes()
    print(f"Seen.txt {len(b)}B head={b[:32]!r}")
    words = [int.from_bytes(b[i:i + 4], "little") for i in range(0, 64, 4)]
    print(" first u32s:", [hex(w) for w in words])
    print(" ascii runs:", [m.group().decode() for m in re.finditer(rb"[ -~]{6,}", b[:4096])][:10])

    exe = ROOT / "reallive_CN.exe"
    eb = exe.read_bytes()
    print(f"\nreallive_CN.exe {len(eb)}B")
    for probe in (b"SEEN", b"seen", b"Seen", b"PACK", b"PACL", b"Reallive"):
        print(f"  {probe!r}: {eb.count(probe)}")

    han = runs(eb, "gbk", lambda c: "\u4e00" <= c <= "\u9fff", 12)
    kana = runs(eb, "cp932", lambda c: "\u3040" <= c <= "\u30ff", 12)
    print(f"  gbk han runs>=12: {len(han)}   cp932 kana runs>=12: {len(kana)}")
    for off, s in sorted(han, key=lambda x: -len(x[1]))[:5]:
        print(f"    han @{off:#08x} {s[:50]}")


if __name__ == "__main__":
    sys.exit(main())
