#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Is Little Busters EX's bytecode XORed past the header?

rlvm keeps a per-game "second level" XOR for KEY titles and applies it after LZ
decompression. LB EX ships `CompressionType=0`, so if the mask is needed at all
we have to apply it ourselves. This tries that and reports whether the result
looks like Japanese prose or is still noise.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine_reallive import (  # noqa: E402
    SECOND_XOR, ScenarioParser, decode_best, read_toc,
)

PATH = r"F:\Galgame\_extract\078-Little Busters\Little Busters! EX\SEEN.TXT"


def apply_second_xor(block: bytes) -> bytes:
    b = bytearray(block)
    for key, offset, length in SECOND_XOR["LBEX"]:
        for i in range(length):
            p = offset + i
            if p < len(b):
                b[p] ^= key[i % 16]
    return bytes(b)


def score(texts: list[str]) -> float:
    s = "".join(texts)
    if not s:
        return -1e9
    kana = sum(1 for c in s if "\u3040" <= c <= "\u30ff")
    han = sum(1 for c in s if "\u4e00" <= c <= "\u9fff")
    half = sum(1 for c in s if "\uff61" <= c <= "\uff9f")
    bad = s.count("\ufffd")
    return (kana * 3 + han) / max(len(s), 1) * 100 - half * 5 - bad * 10


def main() -> None:
    data = Path(PATH).read_bytes()
    scenes = []
    for idx, (offs, ln) in enumerate(read_toc(data)):
        if offs > 0 and ln > 0 and offs + ln <= len(data):
            scenes.append((idx, data[offs:offs + ln]))
    print(f"scenes={len(scenes)}")

    for label, fn in (("raw", lambda b: b), ("xor2", apply_second_xor)):
        tot = 0
        chars = 0
        sample: list[str] = []
        for idx, blk in scenes[:40]:
            try:
                texts = [decode_best(t) for t in ScenarioParser(fn(blk)).parse()]
            except Exception as exc:  # noqa: BLE001
                print(f"  {label} scene {idx} crash {type(exc).__name__}")
                continue
            tot += len(texts)
            chars += sum(len(t) for t in texts)
            if len(sample) < 6:
                sample.extend(texts[:2])
        print(f"\n[{label}] first 40 scenes: lines={tot} chars={chars} score={score(sample):.2f}")
        for t in sample[:8]:
            print("   ", t[:70])


if __name__ == "__main__":
    main()
