#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""061-Ayakashibito: WARC container deep probe.

Goals
  1. entropy / zero-byte ratio  -> is the payload compressed or enciphered?
  2. repeating-key XOR detection via index-of-coincidence on the small file
  3. dump every printable string >=6 from Ayakasi.exe (extensions + engine opcodes)
  4. look for a plaintext name table anywhere in the smallest WAR
"""
from __future__ import annotations

import math
import re
import sys
from collections import Counter
from pathlib import Path

GAME = Path(r"F:\Galgame\_extract\061-Ayakashibito\Future-h")
OUT = Path(r"D:\github\vn-reading\tools\_aya_probe.txt")


def entropy(b: bytes) -> float:
    c = Counter(b)
    n = len(b)
    return -sum(v / n * math.log2(v / n) for v in c.values())


def ascii_runs(b: bytes, minlen: int = 6):
    return [m.group() for m in re.finditer(rb"[\x20-\x7e]{%d,}" % minlen, b)]


def main() -> None:
    lines: list[str] = []

    def say(s: str = "") -> None:
        lines.append(s)

    for name in ("AYAL_T0.WAR", "AYAL_T1.WAR", "AYAL_C0.WAR"):
        p = GAME / name
        raw = p.read_bytes()
        say(f"== {name} size={len(raw)}")
        say(f"   entropy={entropy(raw[:200000]):.3f}  zero_ratio={raw.count(0)/len(raw):.4f}")
        for ln in range(6, 13):
            runs = ascii_runs(raw, ln)
            say(f"   ascii>={ln}: {len(runs)}  e.g. {runs[:6]}")
        say(f"   head 0x40: {raw[:0x40].hex(' ')}")
        # index of coincidence over the first 64KiB, per candidate period
        body = raw[0x10:0x10 + 65536]
        best = []
        for per in range(1, 65):
            tot = 0.0
            for k in range(per):
                col = body[k::per]
                c = Counter(col)
                n = len(col)
                if n < 2:
                    continue
                tot += sum(v * (v - 1) for v in c.values()) / (n * (n - 1))
            best.append((tot / per, per))
        best.sort(reverse=True)
        say(f"   IOC top periods: {[(round(s,5), p) for s, p in best[:8]]}")
        say("")

    exe = GAME / "Ayakasi.exe"
    raw = exe.read_bytes()
    say(f"== Ayakasi.exe {len(raw)} bytes")
    strs = [m.group().decode("ascii") for m in re.finditer(rb"[\x20-\x7e]{4,}", raw)]
    say(f"   {len(strs)} ascii strings >=4")
    say("   --- extension-ish / format-ish ---")
    for s in strs:
        low = s.lower()
        if re.search(r"\.(war|mpk|dat|ini|txt|msd|snr|scn|s|bin|ct|lst|pak|grp|wav|ogg|bmp|png|jpg|mpeg|mpg|avi|ico|exe|dll)$", low) or "warc" in low:
            say(f"     {s}")
    say("   --- script-opcode-ish (lines starting with @ or containing Script) ---")
    for s in strs:
        if s.startswith("@") or "Script" in s or "script" in s:
            say(f"     {s}")

    OUT.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
