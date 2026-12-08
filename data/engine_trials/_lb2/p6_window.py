#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""LB2 probe 6: hexdump a window of one block's body (after second XOR)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))

from engine_reallive import (  # noqa: E402
    SECOND_XOR, _apply_xor2, _scenario_body, read_toc,
)

SEEN = Path(r"F:\Galgame\_extract\078-Little Busters\Little Busters! EX\SEEN.TXT")
KEYS = SECOND_XOR["LBEX"]


def hexdump(b: bytes, base: int, width: int = 16) -> None:
    for i in range(0, len(b), width):
        chunk = b[i:i + width]
        hx = " ".join(f"{c:02x}" for c in chunk)
        asc = "".join(chr(c) if 0x20 <= c < 0x7f else "." for c in chunk)
        print(f"{base + i:06x}  {hx:<48}  {asc}")


def main() -> int:
    idx, start, end = int(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
    mode = sys.argv[4] if len(sys.argv) > 4 else "xor2"
    data = SEEN.read_bytes()
    for i, (offs, ln) in enumerate(read_toc(data)):
        if i != idx:
            continue
        body = _scenario_body(data[offs:offs + ln])[0]
        if mode == "xor2":
            body = _apply_xor2(body, KEYS)
        print(f"scene {idx} len={len(body)} window {start}..{end} mode={mode}")
        hexdump(body[start:end], start)
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
