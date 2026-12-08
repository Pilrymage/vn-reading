#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""LB2 probe 2: hexdump the decompressed bodies of two small blocks (one that
the current pipeline reads fine, one that it does not) and compare structure."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))

from engine_reallive import (  # noqa: E402
    SECOND_XOR, _apply_xor2, _scenario_body, read_toc,
)

SEEN = Path(r"F:\Galgame\_extract\078-Little Busters\Little Busters! EX\SEEN.TXT")
KEYS = SECOND_XOR["LBEX"]


def hexdump(b: bytes, width: int = 16) -> None:
    for i in range(0, len(b), width):
        chunk = b[i:i + width]
        hx = " ".join(f"{c:02x}" for c in chunk)
        asc = "".join(chr(c) if 0x20 <= c < 0x7f else "." for c in chunk)
        print(f"{i:06x}  {hx:<48}  {asc}")


def main() -> int:
    data = SEEN.read_bytes()
    blocks = {}
    for idx, (offs, ln) in enumerate(read_toc(data)):
        if offs > 0 and ln > 0 and offs + ln <= len(data):
            blocks[idx] = data[offs:offs + ln]
    for idx in (int(a) for a in sys.argv[1:]):
        blk = blocks[idx]
        body = _scenario_body(blk)[0]
        print(f"\n===== scene {idx}  toc_len={len(blk)}  body_len={len(body)}")
        print("--- raw (no xor) ---")
        hexdump(body)
        print("--- after LBEX second xor ---")
        hexdump(_apply_xor2(body, KEYS))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
