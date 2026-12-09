#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract Simplified Chinese scripts for `071-Dra+Koi` from `DraKoICHSv1.2.exe`
(MoleBox 2.3 VFS) and build `data/nitro_records/071-Dra+Koi-tree.json`."""
from __future__ import annotations

import collections
import json
import re
import struct
import sys
from pathlib import Path

from unicorn import UC_ARCH_X86, UC_HOOK_CODE, UC_MODE_32, Uc
from unicorn.x86_const import (
    UC_X86_REG_CS,
    UC_X86_REG_DS,
    UC_X86_REG_EAX,
    UC_X86_REG_EIP,
    UC_X86_REG_ES,
    UC_X86_REG_ESP,
    UC_X86_REG_FS,
    UC_X86_REG_GDTR,
    UC_X86_REG_SS,
)
import pefile

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
sys.path.insert(0, str(TOOLS_DIR))
import engine_nitroplus as N  # noqa: E402
from emit import TEXT_KINDS, write_book  # noqa: E402

EXE_PATH = Path(r"F:\Galgame\_extract_zh\071-DraKoi\Dra+KoI v1.2\DraKoICHSv1.2.exe")
ROOT = "071-Dra+Koi-tree"
MARKER = re.compile(r"<MARKER\s+NAME=\"([^\"]*)\"", re.I)

SCENES_ORDER = [
    "DK0100.NPS", "DK0101.NPS", "DK0102.NPS", "DK0103.NPS", "DK0104.NPS",
    "DK0105.NPS", "DK0106.NPS", "DK0107.NPS",
    "DK0200.NPS", "DK0201.NPS", "DK0202.NPS", "DK0203.NPS", "DK0204.NPS",
    "DK0205.NPS", "DK0206.NPS", "DK0207.NPS", "DK0208.NPS", "DK0209.NPS",
    "DK0210.NPS",
    "DK0300.NPS", "DK0301.NPS", "DK0302.NPS", "DK0303.NPS",
    "DK0400.NPS", "DK0401.NPS", "DK0402.NPS",
    "DK0500.NPS", "DK0501.NPS", "DK0502A.NPS", "DK0502B_ED.NPS",
    "DK0503A.NPS", "DK0503B_ED.NPS", "DK0504.NPS", "DK0505.NPS", "DK0506.NPS",
    "DK0600.NPS", "DK0601A.NPS", "DK0601B.NPS",
    "DK0701A_ED.NPS", "DK0701B_ED.NPS",
]
OMAKE_ORDER = ["EX_REC01.NPS", "EX_REC02.NPS", "EX_REC03.NPS", "EX_REC04.NPS"]


def extract_vfs_scripts(exe_path: Path) -> dict[str, bytes]:
    """Mount MoleBox 2.3 VFS in Unicorn and extract all `SCRIPT/*.NPS` files."""
    raw_file = exe_path.read_bytes()
    pe = pefile.PE(data=raw_file)
    ib = pe.OPTIONAL_HEADER.ImageBase
    ep = ib + pe.OPTIONAL_HEADER.AddressOfEntryPoint

    mu = Uc(UC_ARCH_X86, UC_MODE_32)
    mu.mem_map(ib, 0x01000000)
    mu.mem_write(ib, raw_file[: pe.OPTIONAL_HEADER.SizeOfHeaders])
    for sec in pe.sections:
        if sec.SizeOfRawData > 0:
            mu.mem_write(
                ib + sec.VirtualAddress,
                raw_file[sec.PointerToRawData : sec.PointerToRawData + sec.SizeOfRawData],
            )

    STACK_BASE = 0x02000000
    mu.mem_map(STACK_BASE, 0x100000)
    ESP = STACK_BASE + 0x80000

    FS_BASE = 0x03000000
    mu.mem_map(FS_BASE, 0x10000)
    mu.mem_write(FS_BASE + 0x00, struct.pack("<I", 0xFFFFFFFF))
    mu.mem_write(FS_BASE + 0x18, struct.pack("<I", FS_BASE))

    def gdt_entry(base: int, limit: int, access: int, flags: int) -> bytes:
        e = bytearray(8)
        e[0] = limit & 0xFF
        e[1] = (limit >> 8) & 0xFF
        e[2] = base & 0xFF
        e[3] = (base >> 8) & 0xFF
        e[4] = (base >> 16) & 0xFF
        e[5] = access
        e[6] = ((limit >> 16) & 0xF) | ((flags & 0xF) << 4)
        e[7] = (base >> 24) & 0xFF
        return bytes(e)

    gdt = (
        b"\x00" * 8
        + gdt_entry(0, 0xFFFFF, 0x9B, 0xC)
        + gdt_entry(0, 0xFFFFF, 0x93, 0xC)
        + gdt_entry(FS_BASE, 0x1000, 0x93, 0xC)
    )
    mu.mem_write(0x03008000, gdt)
    mu.reg_write(UC_X86_REG_GDTR, (0, 0x03008000, len(gdt) - 1, 0))
    mu.reg_write(UC_X86_REG_CS, 0x08)
    mu.reg_write(UC_X86_REG_DS, 0x10)
    mu.reg_write(UC_X86_REG_SS, 0x10)
    mu.reg_write(UC_X86_REG_ES, 0x10)
    mu.reg_write(UC_X86_REG_FS, 0x18)

    HEAP_BASE = 0x10000000
    mu.mem_map(HEAP_BASE, 0x08000000)
    heap_ptr = [HEAP_BASE]

    def alloc(sz: int) -> int:
        sz = max(16, (sz + 15) & ~15)
        addr = heap_ptr[0]
        heap_ptr[0] += sz
        return addr

    STUB_BASE = 0x04000000
    mu.mem_map(STUB_BASE, 0x10000)
    api_map: dict[int, str] = {}
    stub_idx = [0]

    def add_stub(name: str) -> int:
        for k, v in api_map.items():
            if v == name:
                return k
        saddr = STUB_BASE + stub_idx[0] * 16
        mu.mem_write(saddr, b"\xc3")
        api_map[saddr] = name
        stub_idx[0] += 1
        return saddr

    for entry in pe.DIRECTORY_ENTRY_IMPORT:
        dll = entry.dll.decode()
        for imp in entry.imports:
            nm = imp.name.decode() if imp.name else f"ord_{imp.ordinal}"
            mu.mem_write(imp.address, struct.pack("<I", add_stub(f"{dll}!{nm}")))

    def read_cstr(uc: Uc, addr: int) -> bytes:
        out = bytearray()
        while True:
            b = uc.mem_read(addr, 1)[0]
            if b == 0:
                break
            out.append(b)
            addr += 1
        return bytes(out)

    handles: dict[int, list] = {}
    next_handle = [0x1002]
    mod_bases: dict[str, int] = {
        "<self>": ib,
        "kernel32.dll": 0x77000000,
        "user32.dll": 0x77100000,
        "gdi32.dll": 0x77200000,
        "advapi32.dll": 0x77300000,
    }
    k32_exports = [
        "CreateFileA", "CreateFileW", "ReadFile", "WriteFile", "SetFilePointer",
        "GetFileSize", "GetFileAttributesA", "GetFileAttributesW", "FindFirstFileA",
        "FindNextFileA", "FindClose", "CloseHandle", "GetFileInformationByHandle",
        "GetFileType", "GetModuleFileNameA", "GetModuleHandleA", "LoadLibraryA",
        "LoadLibraryExA", "GetProcAddress", "FreeLibrary", "SetFilePointerEx",
        "LockFile", "UnlockFile", "CreateFileMappingA", "CreateFileMappingW",
        "MapViewOfFile", "UnmapViewOfFile", "VirtualAlloc", "VirtualFree",
        "VirtualProtect", "DeleteFileA", "GetFullPathNameA", "GetFullPathNameW",
        "GetFileTime",
    ]

    def make_dummy_dll(base: int, exports: list[str]) -> None:
        mu.mem_map(base, 0x10000)
        mu.mem_write(base + 0x3C, struct.pack("<I", 0x80))
        mu.mem_write(base + 0x80, b"PE\x00\x00")
        mu.mem_write(base + 0x80 + 0x78, struct.pack("<II", 0x200, 0x100))
        n = len(exports)
        eat_rva, ent_rva, eot_rva, str_rva = 0x300, 0x400, 0x500, 0x600
        mu.mem_write(base + 0x200 + 0x10, struct.pack("<6I", 1, n, n, eat_rva, ent_rva, eot_rva))
        cur_str = str_rva
        for idx, fn in enumerate(exports):
            saddr = add_stub(f"dll!{fn}")
            tramp_rva = 0x1000 + idx * 8
            rel = saddr - (base + tramp_rva + 5)
            mu.mem_write(base + tramp_rva, b"\xe9" + struct.pack("<i", rel))
            mu.mem_write(base + eat_rva + idx * 4, struct.pack("<I", tramp_rva))
            mu.mem_write(base + ent_rva + idx * 4, struct.pack("<I", cur_str))
            mu.mem_write(base + eot_rva + idx * 2, struct.pack("<H", idx))
            bname = fn.encode("latin1") + b"\x00"
            mu.mem_write(base + cur_str, bname)
            cur_str += len(bname)

    make_dummy_dll(0x77000000, k32_exports)
    make_dummy_dll(0x77100000, ["MessageBoxA", "LoadImageA"])
    make_dummy_dll(0x77200000, ["AddFontResourceA", "RemoveFontResourceA"])
    make_dummy_dll(0x77300000, ["RegQueryValueA"])

    def hook_code(uc: Uc, addr: int, size: int, user_data: object) -> None:
        if STUB_BASE <= addr < STUB_BASE + 0x10000:
            name = api_map.get(addr, "unknown")
            esp = uc.reg_read(UC_X86_REG_ESP)
            ret = struct.unpack("<I", uc.mem_read(esp, 4))[0]
            args = struct.unpack("<8I", uc.mem_read(esp + 4, 32))
            short = name.split("!")[-1]
            if short == "GetModuleHandleA":
                mod = read_cstr(uc, args[0]).decode("latin1").lower() if args[0] else "<self>"
                if mod not in mod_bases:
                    base = 0x77400000 + len(mod_bases) * 0x10000
                    mod_bases[mod] = base
                    make_dummy_dll(base, [])
                uc.reg_write(UC_X86_REG_EAX, mod_bases[mod])
                uc.reg_write(UC_X86_REG_ESP, esp + 8)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short in ("LoadLibraryA", "LoadLibraryExA"):
                mod = read_cstr(uc, args[0]).decode("latin1").lower()
                if mod not in mod_bases:
                    base = 0x77400000 + len(mod_bases) * 0x10000
                    mod_bases[mod] = base
                    make_dummy_dll(base, [])
                uc.reg_write(UC_X86_REG_EAX, mod_bases[mod])
                uc.reg_write(UC_X86_REG_ESP, esp + (8 if short == "LoadLibraryA" else 16))
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short == "GetProcAddress":
                fn = read_cstr(uc, args[1]).decode("latin1") if args[1] > 0x10000 else f"ord_{args[1]}"
                uc.reg_write(UC_X86_REG_EAX, add_stub(f"dyn!{fn}"))
                uc.reg_write(UC_X86_REG_ESP, esp + 12)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short == "LocalAlloc":
                uc.reg_write(UC_X86_REG_EAX, alloc(args[1]))
                uc.reg_write(UC_X86_REG_ESP, esp + 12)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short == "LocalFree":
                uc.reg_write(UC_X86_REG_EAX, 0)
                uc.reg_write(UC_X86_REG_ESP, esp + 8)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short == "HeapCreate":
                uc.reg_write(UC_X86_REG_EAX, 0x2001)
                uc.reg_write(UC_X86_REG_ESP, esp + 16)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short == "HeapAlloc":
                p = alloc(args[2])
                if args[1] & 8:
                    uc.mem_write(p, b"\x00" * args[2])
                uc.reg_write(UC_X86_REG_EAX, p)
                uc.reg_write(UC_X86_REG_ESP, esp + 16)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short == "HeapFree":
                uc.reg_write(UC_X86_REG_EAX, 1)
                uc.reg_write(UC_X86_REG_ESP, esp + 16)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short == "VirtualAlloc":
                uc.reg_write(UC_X86_REG_EAX, alloc(args[1]) if args[0] == 0 else args[0])
                uc.reg_write(UC_X86_REG_ESP, esp + 20)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short == "VirtualProtect":
                if args[3]:
                    uc.mem_write(args[3], struct.pack("<I", 0x40))
                uc.reg_write(UC_X86_REG_EAX, 1)
                uc.reg_write(UC_X86_REG_ESP, esp + 20)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short in ("VirtualFree", "InitializeCriticalSection", "EnterCriticalSection", "LeaveCriticalSection", "DeleteCriticalSection"):
                n = 16 if short == "VirtualFree" else 8
                uc.reg_write(UC_X86_REG_EAX, 1)
                uc.reg_write(UC_X86_REG_ESP, esp + n)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short == "FlushInstructionCache":
                uc.reg_write(UC_X86_REG_EAX, 1)
                uc.reg_write(UC_X86_REG_ESP, esp + 16)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short == "GetModuleFileNameA":
                path = b"C:\\DraKoICHSv1.2.exe\x00"
                uc.mem_write(args[1], path[: args[2]])
                uc.reg_write(UC_X86_REG_EAX, len(path) - 1)
                uc.reg_write(UC_X86_REG_ESP, esp + 16)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short == "GetFullPathNameA":
                fn = read_cstr(uc, args[0])
                if not (len(fn) >= 2 and fn[1:2] == b":"):
                    fn = b"C:\\" + fn.lstrip(b"\\/")
                uc.mem_write(args[2], fn + b"\x00")
                if args[3]:
                    idx = fn.rfind(b"\\")
                    uc.mem_write(args[3], struct.pack("<I", args[2] + (idx + 1 if idx >= 0 else 0)))
                uc.reg_write(UC_X86_REG_EAX, len(fn))
                uc.reg_write(UC_X86_REG_ESP, esp + 20)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short == "CreateFileA":
                fn = read_cstr(uc, args[0]).decode("latin1", errors="replace")
                if "drakoichsv1.2.exe" in fn.lower():
                    h = next_handle[0]
                    next_handle[0] += 1
                    handles[h] = [raw_file, 0]
                    uc.reg_write(UC_X86_REG_EAX, h)
                else:
                    uc.reg_write(UC_X86_REG_EAX, 0xFFFFFFFF)
                uc.reg_write(UC_X86_REG_ESP, esp + 32)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short == "GetFileSize":
                h = args[0]
                uc.reg_write(UC_X86_REG_EAX, len(handles[h][0]) if h in handles else 0xFFFFFFFF)
                uc.reg_write(UC_X86_REG_ESP, esp + 12)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short == "SetFilePointer":
                h, dist, _hi, method = args[0], struct.unpack("<i", struct.pack("<I", args[1]))[0], args[2], args[3]
                buf, pos = handles[h]
                if method == 0:
                    pos = dist
                elif method == 1:
                    pos += dist
                elif method == 2:
                    pos = len(buf) + dist
                handles[h][1] = pos
                uc.reg_write(UC_X86_REG_EAX, pos)
                uc.reg_write(UC_X86_REG_ESP, esp + 20)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short == "ReadFile":
                h, buf_ptr, to_read, p_read, _ov = args[0], args[1], args[2], args[3], args[4]
                data, pos = handles[h]
                chunk = data[pos : pos + to_read]
                handles[h][1] = pos + len(chunk)
                uc.mem_write(buf_ptr, chunk)
                if p_read:
                    uc.mem_write(p_read, struct.pack("<I", len(chunk)))
                uc.reg_write(UC_X86_REG_EAX, 1)
                uc.reg_write(UC_X86_REG_ESP, esp + 24)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short == "GetFileTime":
                for i in (1, 2, 3):
                    if args[i]:
                        uc.mem_write(args[i], struct.pack("<II", 0, 0x01C00000))
                uc.reg_write(UC_X86_REG_EAX, 1)
                uc.reg_write(UC_X86_REG_ESP, esp + 20)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short == "GetFileInformationByHandle":
                uc.mem_write(args[1], b"\x00" * 52)
                uc.mem_write(args[1], struct.pack("<I", 0x80))
                uc.mem_write(args[1] + 36, struct.pack("<I", len(raw_file)))
                uc.reg_write(UC_X86_REG_EAX, 1)
                uc.reg_write(UC_X86_REG_ESP, esp + 12)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short in ("GetFileType", "CloseHandle"):
                uc.reg_write(UC_X86_REG_EAX, 1)
                uc.reg_write(UC_X86_REG_ESP, esp + 8)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short == "SetFilePointerEx":
                h = args[0]
                dist = struct.unpack("<q", struct.pack("<II", args[1], args[2]))[0]
                p_new, method = args[3], args[4]
                buf, pos = handles[h]
                if method == 0:
                    pos = dist
                elif method == 1:
                    pos += dist
                elif method == 2:
                    pos = len(buf) + dist
                handles[h][1] = pos
                if p_new:
                    uc.mem_write(p_new, struct.pack("<q", pos))
                uc.reg_write(UC_X86_REG_EAX, 1)
                uc.reg_write(UC_X86_REG_ESP, esp + 24)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short in ("GetFileAttributesA", "GetFileAttributesW"):
                uc.reg_write(UC_X86_REG_EAX, 0xFFFFFFFF)
                uc.reg_write(UC_X86_REG_ESP, esp + 8)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short == "GetVersionExA":
                uc.mem_write(args[0] + 4, struct.pack("<III", 5, 1, 2600))
                uc.reg_write(UC_X86_REG_EAX, 1)
                uc.reg_write(UC_X86_REG_ESP, esp + 8)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short == "GetTickCount":
                uc.reg_write(UC_X86_REG_EAX, 123456)
                uc.reg_write(UC_X86_REG_ESP, esp + 4)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short == "GetCurrentProcessId":
                uc.reg_write(UC_X86_REG_EAX, 1000)
                uc.reg_write(UC_X86_REG_ESP, esp + 4)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short == "GetCurrentProcess":
                uc.reg_write(UC_X86_REG_EAX, 0xFFFFFFFF)
                uc.reg_write(UC_X86_REG_ESP, esp + 4)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short == "GetLastError":
                uc.reg_write(UC_X86_REG_EAX, 0)
                uc.reg_write(UC_X86_REG_ESP, esp + 4)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short in ("SetLastError", "SetUnhandledExceptionFilter"):
                uc.reg_write(UC_X86_REG_EAX, 0)
                uc.reg_write(UC_X86_REG_ESP, esp + 8)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short == "GetSystemTimeAsFileTime":
                uc.reg_write(UC_X86_REG_ESP, esp + 8)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short == "GetEnvironmentVariableA":
                uc.reg_write(UC_X86_REG_EAX, 0)
                uc.reg_write(UC_X86_REG_ESP, esp + 16)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short == "lstrcatA":
                s1 = read_cstr(uc, args[0])
                s2 = read_cstr(uc, args[1])
                uc.mem_write(args[0], s1 + s2 + b"\x00")
                uc.reg_write(UC_X86_REG_EAX, args[0])
                uc.reg_write(UC_X86_REG_ESP, esp + 12)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short == "CharUpperBuffA":
                buf = bytes(uc.mem_read(args[0], args[1])).upper()
                uc.mem_write(args[0], buf)
                uc.reg_write(UC_X86_REG_EAX, args[1])
                uc.reg_write(UC_X86_REG_ESP, esp + 12)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short == "lstrcmpiA":
                s1 = read_cstr(uc, args[0]).lower()
                s2 = read_cstr(uc, args[1]).lower()
                res = 0 if s1 == s2 else (-1 if s1 < s2 else 1)
                uc.reg_write(UC_X86_REG_EAX, res & 0xFFFFFFFF)
                uc.reg_write(UC_X86_REG_ESP, esp + 12)
                uc.reg_write(UC_X86_REG_EIP, ret)
            elif short == "MessageBoxA":
                uc.reg_write(UC_X86_REG_EAX, 6)
                uc.reg_write(UC_X86_REG_ESP, esp + 20)
                uc.reg_write(UC_X86_REG_EIP, ret)
            else:
                raise RuntimeError(f"Unhandled API {name}")
        elif addr == 0x4273D2:
            uc.emu_stop()

    mu.hook_add(UC_HOOK_CODE, hook_code, begin=STUB_BASE, end=STUB_BASE + 0x10000)
    mu.hook_add(UC_HOOK_CODE, hook_code, begin=0x4273D2, end=0x4273D4)
    mu.mem_write(ESP, struct.pack("<I", 0xDEADBEEF))
    mu.reg_write(UC_X86_REG_ESP, ESP)
    mu.emu_start(ep, 0x4273D9, count=50000000)

    heap = bytes(mu.mem_read(HEAP_BASE, heap_ptr[0] - HEAP_BASE))
    ctx = struct.unpack("<I", mu.mem_read(0x43A730, 4))[0]
    count = struct.unpack("<I", mu.mem_read(ctx + 0xC, 4))[0]
    table_va = struct.unpack("<I", mu.mem_read(ctx + 0x8, 4))[0]

    SCRATCH_STR = alloc(4096)
    SCRATCH_BUF = alloc(2 * 1024 * 1024)
    SCRATCH_OUT = alloc(64)
    RET_TRAP = STUB_BASE + 0xFF00
    mu.mem_write(RET_TRAP, b"\xcc")

    def call_stdcall(func_addr: int, *c_args: int) -> int:
        esp = STACK_BASE + 0x40000
        frame = struct.pack("<I", RET_TRAP) + b"".join(struct.pack("<I", a) for a in c_args)
        mu.mem_write(esp, frame)
        mu.reg_write(UC_X86_REG_ESP, esp)
        mu.emu_start(func_addr, RET_TRAP, count=20000000)
        return mu.reg_read(UC_X86_REG_EAX)

    mbx_CreateFileA = 0x432987
    mbx_ReadFile = 0x432AD3
    mbx_CloseHandle = 0x432AAC

    out: dict[str, bytes] = {}
    for idx in range(count):
        entry_va = struct.unpack("<I", mu.mem_read(table_va + idx * 16, 4))[0]
        fn_p, _off, sz, _fl = struct.unpack_from("<4I", mu.mem_read(entry_va, 16))
        s = read_cstr(mu, fn_p).decode("latin1", errors="replace")
        if not s.upper().startswith("SCRIPT\\") or not s.upper().endswith(".NPS"):
            continue
        mu.mem_write(SCRATCH_STR, ("C:\\" + s).encode("latin1") + b"\x00")
        h = call_stdcall(mbx_CreateFileA, SCRATCH_STR, 0x80000000, 1, 0, 3, 0x80, 0)
        if h in (0, 0xFFFFFFFF):
            raise RuntimeError(f"Failed to open VFS entry {s}")
        call_stdcall(mbx_ReadFile, h, SCRATCH_BUF, sz, SCRATCH_OUT, 0)
        nread = struct.unpack("<I", mu.mem_read(SCRATCH_OUT, 4))[0]
        call_stdcall(mbx_CloseHandle, h)
        out[s.split("\\", 1)[1].upper()] = bytes(mu.mem_read(SCRATCH_BUF, nread))
    return out


def parse_nps_zh(raw: bytes) -> tuple[str, list[dict]]:
    text = N.decode_mixed_gbk(raw)
    mk = MARKER.findall(text)
    marker = mk[0] if mk else ""
    # Insert <k> before each mid-block //【speaker】 cue so each dialogue keeps its own speaker
    text = re.sub(r"(?m)^(\s*//\s*[【\[][^】\]]+[】\]])", r"<k>\n\1", text)
    recs, _status = N.parse_document(text, "gbk")
    recs = N.merge_continuations([r for r in recs if r.get("text")])
    return marker, recs


def main() -> int:
    scripts = extract_vfs_scripts(EXE_PATH)
    print(f"Extracted {len(scripts)} .NPS scripts from {EXE_PATH.name}")

    out: list[dict] = []
    out.append({"kind": "part", "speaker": "", "text": "第一部　本篇（四十景）"})
    for i, fname in enumerate(SCENES_ORDER, 1):
        marker, recs = parse_nps_zh(scripts[fname])
        mtitle = marker.lstrip("#").strip() or "（无题・本篇终局）"
        sec_title = f"第{i:02d}景　{mtitle}　（script\\{fname.lower()}）"
        out.append({"kind": "section", "speaker": "", "text": sec_title})
        out.extend(recs)
        out.append({"kind": "pagebreak", "speaker": "", "text": ""})

    out.append({"kind": "part", "speaker": "", "text": "第二部　回想（四景）"})
    cn_nums = ["一", "二", "三", "四"]
    for i, fname in enumerate(OMAKE_ORDER, 1):
        _mk, recs = parse_nps_zh(scripts[fname])
        out.append({"kind": "section", "speaker": "", "text": f"回想{cn_nums[i - 1]}　script\\{fname.lower()}"})
        out.extend(recs)
        out.append({"kind": "pagebreak", "speaker": "", "text": ""})

    body = [r for r in out if r["kind"] in TEXT_KINDS]
    chars = sum(len(r["text"]) for r in body)
    spk = collections.Counter(r["speaker"] for r in body if r["kind"] == "speech" and r["speaker"])
    print(f"Built {len(body)} records / {chars} chars; top speakers: {spk.most_common(5)}")

    # Preserve existing cover if present
    existing = REPO_ROOT / "data" / "nitro_records" / f"{ROOT}.json"
    cover = None
    if existing.exists():
        cover = json.loads(existing.read_text(encoding="utf-8")).get("cover")

    out_path = write_book(
        root=ROOT,
        records=out,
        file=str(EXE_PATH.name),
        codec="gbk",
        engine="nitroplus",
        tag="熟肉",
        title="龙†恋（Dra+KoI）",
        note="从 DraKoICHSv1.2.exe（MoleBox 2.3 虚拟文件系统）提取 44 景全简体中文脚本（CR.Hellsing 汉化版），去除原版归档中的重复第二份备份。",
        cover=cover,
    )
    print("Wrote", out_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
