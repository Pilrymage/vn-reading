#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Is Kanon's dialogue text shifted, XORed, or glyph-indexed?

After the PACL/PACK/LZ layers unpack cleanly (the font name `TPC32` comes out as
ASCII, so the container work is right), dialogue strings still decode to
halfwidth-katakana noise:

    A7 DA A5 CE B4 D6 B3 51 BB 5C A6 9A 59 A1 41  -> "ｧﾚ･ﾎｴﾖｳQｻ\\ｦ暲Y｡A"

That is the signature of a byte-level transform, not of a wrong container. This
tries the cheap hypotheses in order (single-byte XOR over 0..255, +-0x20 shifts,
high-bit clear/set) and reports the best CP932 kana yield for each.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine_avg32 import PaclArchive, iter_strings  # noqa: E402

PATH = r"F:\Galgame\_extract\083-Kanon\KANON（汉化）\DAT\SEEN.TXT"


def kana_yield(blob: bytes) -> float:
    """Fraction of decoded characters that are kana — the probe for 'real text'."""
    s = blob.decode("cp932", "replace")
    if not s:
        return 0.0
    kana = sum(1 for c in s if "\u3040" <= c <= "\u30ff")
    return kana / len(s)


def main() -> None:
    arc = PaclArchive.open(PATH)
    blobs = []
    for i in range(len(arc.entries)):
        try:
            payload = arc.read_entry(i)
        except Exception:  # noqa: BLE001
            continue
        for _off, raw in iter_strings(payload):
            if len(raw) >= 8:
                blobs.append(raw)
        if len(blobs) > 4000:
            break
    blob = b"".join(blobs)
    print(f"sample strings={len(blobs)} bytes={len(blob)}")
    print(f"  as-is           kana={kana_yield(blob):.4f}")

    best = []
    for k in range(1, 256):
        x = bytes(b ^ k for b in blob)
        best.append((kana_yield(x), f"xor {k:#04x}"))
    for shift in (-0x20, 0x20, -0x80, 0x80, -1, 1):
        x = bytes((b + shift) & 0xFF for b in blob)
        best.append((kana_yield(x), f"shift {shift:+#x}"))
    best.append((kana_yield(bytes(b | 0x80 for b in blob)), "set high bit"))
    best.append((kana_yield(bytes(b & 0x7F for b in blob)), "clear high bit"))
    best.sort(reverse=True)
    for score, label in best[:6]:
        print(f"  {label:16s} kana={score:.4f}")

    top = best[0][1]
    print(f"\nbest transform: {top}")
    if top.startswith("xor"):
        k = int(top.split()[1], 16)
        x = bytes(b ^ k for b in blob)
        for enc in ("cp932", "gbk"):
            print(f"  {enc}: {x[:120].decode(enc, 'replace')}")


if __name__ == "__main__":
    main()
