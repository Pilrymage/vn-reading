#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Hex dump specific offsets and try to read text around them."""
from __future__ import annotations

import sys

TARGETS = [
    (r"F:\Galgame\_extract\078-Little Busters\Little Busters! EX\SEEN.TXT", [0x0, 0x13880, 0x179f4]),
    (r"F:\Galgame\_extract\078-Little Busters\Little Busters! EX\seen_sc.bin", [0x0, 0x4000]),
    (r"F:\Galgame\_extract\083-Kanon\KANON（汉化）\DAT\SEEN.TXT", [0x0, 0x3f0, 0xa40, 0xebe]),
]


def look(b: bytes, off: int, n: int = 96) -> None:
    chunk = b[off:off + n]
    print(f"  @{off:#08x}: " + " ".join(f"{x:02x}" for x in chunk))
    for enc in ("cp932", "gbk", "utf-16-le"):
        try:
            s = chunk.decode(enc, "replace")
        except Exception:  # noqa: BLE001
            continue
        s = "".join(c if c.isprintable() else "." for c in s)
        print(f"    {enc:9s}| {s}")


def main() -> None:
    for path, offs in TARGETS:
        b = open(path, "rb").read()
        print(f"\n=== {path.split(chr(92))[-1]}  {len(b)}B")
        for o in offs:
            look(b, o)
        # where are the first plain-text runs?
        runs, cur, start = [], [], 0
        for i, x in enumerate(b[:200000]):
            if 0x20 <= x < 0x7f or 0x8140 <= (x << 8) <= 0xfeff or x >= 0x81:
                if not cur:
                    start = i
                cur.append(x)
            else:
                if len(cur) >= 12:
                    runs.append((start, bytes(cur)))
                cur = []
        print(f"  first long text-ish runs in first 200KB: {len(runs)}")
        for s, r in runs[:6]:
            print(f"   {s:#08x} cp932={r.decode('cp932', 'replace')[:40]!r}")
            print(f"            gbk ={r.decode('gbk', 'replace')[:40]!r}")


if __name__ == "__main__":
    sys.exit(main())
