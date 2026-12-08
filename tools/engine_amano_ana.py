#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Static helpers for the *unpacked* ef_fd image (out/085_ef/image.bin).

The image dumped by `engine_amano_unpack.py` is flat: file offset == RVA.

usage:  python tools/engine_amano_ana.py fn <rva> [max] [--plain]
        python tools/engine_amano_ana.py callers <rva>
        python tools/engine_amano_ana.py refs <imm32>
        python tools/engine_amano_ana.py start <rva>      # guess function start
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

import capstone

IMG = Path(__file__).resolve().parent.parent / "out" / "085_ef" / "image.bin"
BASE = 0x400000
MD = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
MD.detail = False


def image() -> bytes:
    return IMG.read_bytes()


def func_start(img: bytes, rva: int, back: int = 0x800) -> int:
    """Walk back to the byte after a `ret`/`int3` pad (MSVC/MSVC-SEH layout)."""
    lo = max(0, rva - back)
    i = rva
    while i > lo:
        if img[i - 1] in (0xC3, 0xCC) and img[i] in (0xCC, 0x90, 0x55, 0x8B, 0x6A, 0x64, 0x53, 0x56, 0x57, 0x83, 0x81):
            # skip cc padding
            j = i
            while j < rva and img[j] == 0xCC:
                j += 1
            if j >= rva:
                return rva
            return j
        i -= 1
    return lo


def cmd_fn(rva: int, n: int, plain: bool) -> int:
    img = image()
    s = func_start(img, rva)
    print("function start guess: %06x (target %06x)" % (s, rva))
    for i, ins in enumerate(MD.disasm(img[s:s + n * 8], s)):
        if i >= n:
            break
        if not plain and not (ins.mnemonic in ("call", "jmp", "ret", "push", "lea", "mov", "cmp", "test")
                              and ("0x4" in ins.op_str or "call" in ins.mnemonic or "0x4d" in ins.op_str)):
            continue
        mark = " <<<" if ins.address == rva else ""
        print("%06x  %-18s %s %s%s" % (ins.address, ins.bytes.hex(), ins.mnemonic, ins.op_str, mark))
    return 0


def cmd_callers(rva: int) -> int:
    img = image()
    hits = []
    for off in range(len(img) - 5):
        if img[off] == 0xE8:
            if off + 5 + struct.unpack_from("<i", img, off + 1)[0] == rva:
                hits.append(off)
    print("callers of %06x: %s" % (rva, " ".join("%x" % h for h in hits)))
    for h in hits:
        print("  func of %06x -> %06x" % (h, func_start(img, h)))
    return 0


def cmd_refs(imm: int) -> int:
    img = image()
    pat = struct.pack("<I", imm)
    out = []
    i = 0
    while True:
        j = img.find(pat, i)
        if j < 0:
            break
        out.append(j)
        i = j + 1
    print("refs to %08x: %s" % (imm, " ".join("%x" % h for h in out)))
    return 0


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 1
    cmd = argv[0]
    if cmd == "fn":
        plain = "--plain" in argv
        rest = [a for a in argv[1:] if not a.startswith("--")]
        return cmd_fn(int(rest[0], 0), int(rest[1]) if len(rest) > 1 else 400, plain)
    if cmd == "callers":
        return cmd_callers(int(argv[1], 0))
    if cmd == "refs":
        return cmd_refs(int(argv[1], 0))
    if cmd == "start":
        img = image()
        print("%06x" % func_start(img, int(argv[1], 0)))
        return 0
    print(__doc__)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
