#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Text-blob scanner: how much readable cp932/gbk/utf-16 prose is in a file.

Runs before any container decoding, so a title whose *index* is obfuscated
can still be judged cheaply: if the payload is plaintext, the string table is
findable by decoding, and only the ordering needs work.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

CJK_HAN = re.compile(r"[\u4e00-\u9fff]")
KANA = re.compile(r"[\u3040-\u30ff]")
CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def runs(blob: bytes, codec: str, minlen: int = 4) -> tuple[int, int, list[str]]:
    """Split on control bytes, decode each run, keep ones that look like prose."""
    kept: list[str] = []
    total = 0
    for raw in re.split(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]+", blob):
        if len(raw) < minlen or len(raw) > 20000:
            continue
        try:
            s = raw.decode(codec)
        except UnicodeDecodeError:
            continue
        if CTRRL := CTRL.search(s):
            _ = CTRRL
            continue
        if not s.strip():
            continue
        kept.append(s)
        total += len(s)
    return len(kept), total, kept


def report(path: Path, sample: int = 5) -> None:
    blob = path.read_bytes()
    print(f"=== {path.name}  {len(blob)} B")
    for codec in ("gbk", "cp932", "utf-16le"):
        n, tot, kept = runs(blob, codec)
        if not n:
            print(f"  {codec:9s} runs=0")
            continue
        kana = sum(len(KANA.findall(s)) for s in kept)
        han = sum(len(CJK_HAN.findall(s)) for s in kept)
        print(f"  {codec:9s} runs={n:6d} chars={tot:8d} han={han:8d} kana={kana:8d}")
        for s in kept[:3]:
            print(f"      {s[:70]!r}")


def main() -> None:
    for a in sys.argv[1:]:
        report(Path(a))


if __name__ == "__main__":
    main()
