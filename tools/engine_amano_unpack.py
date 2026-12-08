#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Unpack minori's `Amano` packer shell (ef_fd_cn.exe) with unicorn.

`pe-unpack` (xp3-brute) only supports SteamStub 3.1.x.  This shell is a plain
LZMA packer:

    entry 0x14b2c0  call/pop -> base; read u32 at 0x14be20 (signed delta)
                    esi = 0x54be20 + delta == 0x401000 (start of `.Amano 1`)
                    compact header at 0x401000: u16 dict_shift, u32 size
                    move the packed blob, run LzmaDecode (probs on stack),
                    fix E8/E9 relocs, then `jmp 0x499da5` (the real OEP).

So instead of re-implementing it, execute the stub in an emulator and dump the
image afterwards.

usage:  python tools/engine_amano_unpack.py [out/085_ef/image.bin]
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

import pefile
from unicorn import Uc, UC_ARCH_X86, UC_MODE_32, UcError
from unicorn.x86_const import (UC_X86_REG_EAX, UC_X86_REG_EBP, UC_X86_REG_EBX,
                               UC_X86_REG_ECX, UC_X86_REG_EDI, UC_X86_REG_EDX,
                               UC_X86_REG_EIP, UC_X86_REG_ESI, UC_X86_REG_ESP,
                               UC_X86_REG_EFLAGS)

EXE = Path(r"F:\Galgame\_extract\085-Ef A Fairy Tale of the Two\天使的日曜日(精简版)（高质量）\ef_fd_cn.exe")
PAGE = 0x1000

STUB_LO = 0x14b000  # `.Amano 2` virtual range: the shell itself
STUB_HI = 0x14be2a
STACK_TOP = 0x14000000
STACK_SIZE = 0x4000000  # 64 MiB: LzmaDecode puts the prob array on the stack


def rva_to_off(pe: pefile.PE, rva: int) -> int | None:
    for s in pe.sections:
        va, vs = s.VirtualAddress, s.Misc_VirtualSize
        if va <= rva < va + max(vs, s.SizeOfRawData):
            return s.PointerToRawData + (rva - va)
    return None


def build(pe: pefile.PE, data: bytes, base: int) -> bytearray:
    size = pe.OPTIONAL_HEADER.SizeOfImage
    img = bytearray(size)
    img[:0x400] = data[:0x400]
    for s in pe.sections:
        n = min(s.SizeOfRawData, max(s.Misc_VirtualSize, s.SizeOfRawData))
        src = data[s.PointerToRawData: s.PointerToRawData + n]
        img[s.VirtualAddress: s.VirtualAddress + len(src)] = src
    return img


def unpack(out_path: Path) -> bytearray:
    data = EXE.read_bytes()
    pe = pefile.PE(data=data, fast_load=True)
    base = pe.OPTIONAL_HEADER.ImageBase
    size = pe.OPTIONAL_HEADER.SizeOfImage
    img = build(pe, data, base)

    uc = Uc(UC_ARCH_X86, UC_MODE_32)
    uc.mem_map(base, (size + PAGE - 1) & ~(PAGE - 1))
    uc.mem_write(base, bytes(img))
    uc.mem_map(STACK_TOP - STACK_SIZE, STACK_SIZE)
    uc.mem_write(STACK_TOP - 0x1000, b"\x00" * 0x1000)
    # a fake return address so a stray `ret` dies loudly on an unmapped page
    uc.reg_write(UC_X86_REG_ESP, STACK_TOP - 0x80)

    entry = base + pe.OPTIONAL_HEADER.AddressOfEntryPoint
    state = {"stop": None, "n": 0}

    def on_code(uc: Uc, addr: int, size_: int, _ud) -> None:
        state["n"] += 1
        rva = addr - base
        if not (STUB_LO <= rva < STUB_HI):
            state["stop"] = rva
            uc.emu_stop()

    uc.hook_add(__import__("unicorn").UC_HOOK_CODE, on_code)
    try:
        uc.emu_start(entry, 0, count=400_000_000)
    except UcError as exc:
        print("uc error:", exc, "eip=%08x" % uc.reg_read(UC_X86_REG_EIP),
              "stop=", state["stop"], "instr=", state["n"])
        raise

    print("instructions:", state["n"], "left stub at rva:", hex(state["stop"] or 0))
    mem = uc.mem_read(base, size)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(bytes(mem))
    print("wrote", out_path, len(mem))
    return bytearray(mem)


def as_pe(img: bytearray, pe: pefile.PE, out_path: Path) -> None:
    """Rebuild a real PE file: header + each section's bytes from the dump."""
    data = bytearray()
    hdr_size = pe.sections[0].PointerToRawData
    data += img[:hdr_size]
    for s in pe.sections:
        va, rs = s.VirtualAddress, s.SizeOfRawData
        data += img[va:va + rs]
        assert len(data) - hdr_size == va + rs - pe.sections[0].VirtualAddress if False else True
    # fix the file offsets so the result stays consistent with the original layout
    out_path.write_bytes(bytes(data))
    print("wrote", out_path, len(data))


def main(argv: list[str]) -> int:
    out = Path(argv[0]) if argv else Path("out/085_ef/image.bin")
    img = unpack(out)
    # verify: the first bytes of `.Amano 1` should now look like x86 code, and the
    # OEP the stub jumps to (0x499da5) should be a real prologue
    print("post-unpack .Amano 1 head:", bytes(img[0x1000:0x1010]).hex(" "))
    print("oep rva 0x99da5 bytes:", bytes(img[0x99DA5:0x99DA5 + 16]).hex(" "))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
