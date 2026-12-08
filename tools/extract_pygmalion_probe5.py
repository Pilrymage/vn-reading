#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""076: inspect .msc string context so the text extractor can tell
dialogue from resource names / config tables.

For every u32-length prefixed string we print the 8 bytes before it
(probable opcode) and the string, for one story file.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

MPK = Path(r"F:\Galgame\_extract\076-Pygmalion of Overlapping Shadows\_mpk")
OUT = Path(r"D:\github\vn-reading\tools\_msc_ctx.txt")


def txt(bs: bytes) -> str | None:
    try:
        s = bs.decode("shift_jis")
    except Exception:
        return None
    if not s:
        return None
    return s


def main() -> None:
    lines: list[str] = []
    say = lines.append
    for nm in ("yan_060.msc", "agreement_011.msc"):
        raw = (MPK / nm).read_bytes()
        say(f"\n########## {nm}  {len(raw)} bytes")
        n = len(raw)
        i = 0
        hits = 0
        while i + 4 <= n:
            ln = struct.unpack_from("<I", raw, i)[0]
            if 2 <= ln <= 2000 and i + 4 + ln <= n:
                blob = raw[i + 4:i + 4 + ln]
                s = txt(blob)
                if s is not None and s.isprintable():
                    ctx = raw[max(0, i - 8):i]
                    say(f"  @{i:#06x} ctx={ctx.hex(' '):24s} len={ln:4d} {s!r}")
                    hits += 1
                    i += 4 + ln
                    continue
            i += 1
        say(f"  -- {hits} strings")

    OUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
