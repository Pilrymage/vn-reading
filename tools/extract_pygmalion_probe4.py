#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""076: is there a Chinese script?  Agreement_chs.exe structure hunt.

Checks
  - PE sections + entropy (packed? StarForce?)
  - overlay after the last section
  - embedded MPK (table_off + count*40 == len) anywhere
  - shift-jis vs gbk text density of the whole file
"""
from __future__ import annotations

import math
import re
import struct
import sys
from collections import Counter
from pathlib import Path

GAME = Path(r"F:\Galgame\_extract\076-Pygmalion of Overlapping Shadows\愿望的碎片与白银契约者")
OUT = Path(r"D:\github\vn-reading\tools\_chs_probe.txt")


def ent(b: bytes) -> float:
    if not b:
        return 0.0
    c = Counter(b)
    n = len(b)
    return -sum(v / n * math.log2(v / n) for v in c.values())


def pe_sections(raw: bytes):
    e_lfanew = struct.unpack_from("<I", raw, 0x3C)[0]
    assert raw[e_lfanew:e_lfanew + 4] == b"PE\0\0"
    nsec = struct.unpack_from("<H", raw, e_lfanew + 6)[0]
    optsz = struct.unpack_from("<H", raw, e_lfanew + 20)[0]
    base = e_lfanew + 24 + optsz
    for i in range(nsec):
        o = base + i * 40
        name = raw[o:o + 8].rstrip(b"\0").decode("latin-1")
        vsize, vaddr, rsize, raddr = struct.unpack_from("<IIII", raw, o + 8)
        yield name, vaddr, vsize, raddr, rsize


def main() -> None:
    lines: list[str] = []
    say = lines.append
    for exe in ("Agreement_chs.exe", "Agreement.exe", "SFS_AGREEMENT.exe", "protect.dll"):
        p = GAME / exe
        if not p.exists():
            continue
        raw = p.read_bytes()
        say(f"\n===== {exe}  {len(raw)} bytes  entropy={ent(raw):.3f}")
        end = 0
        try:
            for name, va, vs, ra, rs in pe_sections(raw):
                say(f"   {name:9s} vaddr={va:#010x} vsize={vs:>9} raw={ra:#010x} rsize={rs:>9} ent={ent(raw[ra:ra+rs]):.3f}")
                end = max(end, ra + rs)
        except Exception as e:
            say(f"   PE parse failed: {e}")
        if end and end < len(raw):
            ov = raw[end:]
            say(f"   overlay {len(ov)} bytes at {end:#x} ent={ent(ov):.3f}")
            say(f"   overlay head: {ov[:64].hex(' ')}")
            # embedded mpk?
            for m in re.finditer(rb"(?s)", b""):
                pass
        # embedded MPK signature search: a u32 pair (off,count) with off+count*40==len? hard.
        # instead: look for the unmasked name-table signature "\\Scenario\\" xor 0x58
        sig = bytes(b ^ 0x58 for b in b"\\Scenario\\")
        say(f"   xor0x58 '\\Scenario\\' occurrences: {raw.count(sig)}")
        sig2 = b"\\Scenario\\"
        say(f"   plain '\\Scenario\\' occurrences: {raw.count(sig2)}")
        # text density
        for enc, lead in (("shift_jis", rb"(?:[\x81-\x9f\xe0-\xef][\x40-\xfc]){3,}"),
                          ("gbk", rb"(?:[\xb0-\xf7][\xa1-\xfe]){3,}"),
                          ("utf16le-ja", rb"(?:[\x00-\xff][\x30-\x9f]){6,}")):
            hits = re.findall(lead, raw)
            msg = []
            for h in hits[:5]:
                try:
                    msg.append(h.decode(enc.replace("-ja", "")))
                except Exception:
                    msg.append("<fail>")
            say(f"   {enc}: n={len(hits)} sample={msg}")
        for m in re.finditer(rb"[\x20-\x7e]{12,}", raw):
            s = m.group()
            if b"Scenario" in s or b".msc" in s or b".mpk" in s:
                say(f"      ascii @{m.start():#x}: {s[:70]!r}")

    OUT.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
