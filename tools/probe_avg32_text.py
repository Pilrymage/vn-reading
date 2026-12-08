#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Where does the text live inside an AVG32 `SEENxxx.TXT` payload?

The payload is plain (no compression wins), so the question is only the record
grammar. This prints every place where CP932 kana shows up, with the preceding
bytes, so the framing can be read off real examples instead of guessed.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

PATH = r"F:\Galgame\_extract\083-Kanon\KANON（汉化）\DAT\SEEN.TXT"


def kana_hits(payload: bytes, want: int = 8) -> list[int]:
    spans = []
    i = 0
    n = len(payload)
    while i < n - 1:
        if 0x81 <= payload[i] <= 0x9F or 0xE0 <= payload[i] <= 0xEF:
            j = i
            cnt = 0
            while j < n and (0x81 <= payload[j] <= 0x9F or 0xE0 <= payload[j] <= 0xEF) and j + 1 < n:
                ch = payload[j:j + 2].decode("cp932", "replace")
                if "\u3040" <= ch <= "\u30ff":
                    cnt += 1
                    j += 2
                else:
                    break
            if cnt >= 3:
                spans.append(i)
                i = j
                continue
        i += 1
    return spans[:want]


def main() -> None:
    b = Path(PATH).read_bytes()
    count = struct.unpack_from("<I", b, 0x10)[0]
    shown = 0
    for k in range(count):
        base = 0x20 + k * 32
        off, a, _c, _d = struct.unpack_from("<IIII", b, base + 16)
        payload = b[off + 16:off + a]
        hits = kana_hits(payload)
        if not hits:
            continue
        name = b[base:base + 16].split(b"\0")[0].decode("ascii", "replace")
        print(f"\n[{k}] {name} payload={len(payload)}B kana-spans={len(hits)}")
        for h in hits[:6]:
            lo = max(0, h - 24)
            ctx = payload[lo:h + 32]
            print(f"   @{h:#06x} before={payload[lo:h]!r}")
            print(f"            text={ctx.decode('cp932', 'replace')[24:]}".replace("\n", " "))
        shown += 1
        if shown >= 3:
            break


if __name__ == "__main__":
    main()
