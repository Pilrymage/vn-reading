#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Dump / disassemble the `Amano` sections of minori's `ef_fd_cn.exe`.

The exe is 3 sections: `.Amano\\x001` (418,816 B, entropy 8.000 = encrypted
code), `.Amano\\x002` (4,096 B, holds the x86 SEH tables and the entry point),
`.Amano` (239,616 B, data).  `pe-unpack` in xp3-brute only knows
SteamStub 3.1.x, so the entry stub is disassembled here instead.

usage:  python tools/engine_amano_dis.py sections
        python tools/engine_amano_dis.py dis <rva> [n_instr]
        python tools/engine_amano_dis.py dump <rva> <size>
"""
from __future__ import annotations

import sys
from pathlib import Path

import capstone
import pefile

EXE = Path(r"F:\Galgame\_extract\085-Ef A Fairy Tale of the Two\天使的日曜日(精简版)（高质量）\ef_fd_cn.exe")


class Image:
    def __init__(self, path: Path = EXE) -> None:
        self.path = path
        self.data = path.read_bytes()
        self.pe = pefile.PE(data=self.data, fast_load=True)
        self.base = self.pe.OPTIONAL_HEADER.ImageBase
        self.sections = list(self.pe.sections)

    def sec_of(self, rva: int):
        for s in self.sections:
            va = s.VirtualAddress
            if va <= rva < va + max(s.Misc_VirtualSize, s.SizeOfRawData):
                return s
        return None

    def read(self, rva: int, size: int) -> bytes:
        s = self.sec_of(rva)
        if s is None:
            return b""
        off = rva - s.VirtualAddress
        return self.data[s.PointerToRawData + off: s.PointerToRawData + off + size]


def sections(img: Image) -> None:
    for s in img.sections:
        print("%-14r va=%08x vs=%08x raw=%08x rs=%08x ch=%08x"
              % (s.Name, s.VirtualAddress, s.Misc_VirtualSize,
                 s.PointerToRawData, s.SizeOfRawData, s.Characteristics))
    print("entry rva=%08x" % img.pe.OPTIONAL_HEADER.AddressOfEntryPoint)
    print("relocs:", hex(img.pe.OPTIONAL_HEADER.DATA_DIRECTORY[5].VirtualAddress),
          hex(img.pe.OPTIONAL_HEADER.DATA_DIRECTORY[5].Size))
    for i in range(16):
        d = img.pe.OPTIONAL_HEADER.DATA_DIRECTORY[i]
        if d.VirtualAddress:
            print("  dir[%2d] rva=%08x size=%08x" % (i, d.VirtualAddress, d.Size))


def dis(img: Image, rva: int, count: int) -> None:
    code = img.read(rva, 4096)
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
    md.detail = False
    for i, ins in enumerate(md.disasm(code, img.base + rva)):
        if i >= count:
            break
        print("%08x  %-24s %s %s" % (ins.address, ins.bytes.hex(), ins.mnemonic, ins.op_str))


def dump(img: Image, rva: int, size: int) -> None:
    blob = img.read(rva, size)
    for i in range(0, len(blob), 16):
        print("%08x  %s" % (rva + i, blob[i:i + 16].hex(" ")))


def main(argv: list[str]) -> int:
    img = Image()
    if not argv or argv[0] == "sections":
        sections(img)
        return 0
    if argv[0] == "dis":
        dis(img, int(argv[1], 0), int(argv[2]) if len(argv) > 2 else 200)
        return 0
    if argv[0] == "dump":
        dump(img, int(argv[1], 0), int(argv[2], 0x100))
        return 0
    print(__doc__)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
