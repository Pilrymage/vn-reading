#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract Simplified Chinese script for 046-Suika (《水夏 A.S.+》) into 046-Suika-tree.json.

`Suika ASPLUS CN.exe` packages the localized Circus `.mes` scripts inside a
MoleBox 4 (`STEELBOX` SPACK) virtual filesystem in its PE overlay. This tool
can either read an already-extracted VFS directory (`--vfs-dir`) or unpack the
`AdvData/MES/*.mes` scripts directly in memory from `Suika ASPLUS CN.exe` via
`unicorn` + `pefile`, parse the `-0x20` shifted GBK Circus bytecode, organize
the 452 unique story scripts into 9 route parts, and emit
`data/nitro_records/046-Suika-tree.json`.
"""
from __future__ import annotations

import argparse
import collections
import glob
import json
import os
import re
import struct
import sys
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
OUT_JSON = REPO_ROOT / "data" / "nitro_records" / "046-Suika-tree.json"
DEFAULT_EXE = Path(r"F:\Galgame\_extract_zh\046-Suika\水夏 A.S.+\Suika ASPLUS CN.exe")

# Order: (part_title, entry_scripts, prefix_fallback_filter)
PARTS_SPEC: list[tuple[str, list[str], Any]] = [
    ("序章　七夕・序幕", ["prologue.mes", "40707_00.mes", "40707_01.mes", "40707_02.mes"], lambda f: f in ("prologue.mes", "40707_00.mes", "40707_01.mes", "40707_02.mes")),
    ("第一章　水濑伊月・水濑小夜篇", ["10720_0.mes"], lambda f: f.startswith("10")),
    ("第二章　白河沙耶香・七条美绘篇", ["20718_01.mes"], lambda f: f.startswith("20")),
    ("第三章　京谷透子・京谷茜篇", ["30714_0.mes"], lambda f: f.startswith("30")),
    ("第四章　白河千岁・无名少女篇", ["40715_00.mes", "40802_a08.mes", "40000_00.mes", "40000_02.mes", "40000_06.mes"], lambda f: f.startswith("40") and not f.startswith("40707_")),
    ("第零章　少女与小鸟", ["00701_00.mes", "00706_06.mes", "00706_06a.mes"], lambda f: f.startswith("00")),
    ("水夏超外传　上代萌篇", ["moe_00.mes"], lambda f: f.startswith("moe_")),
    ("A.S.+ 追加篇　少女与小姐篇", ["tuika_01.mes"], lambda f: f.startswith("tuika_")),
    ("特典小剧场", ["sp.mes"], lambda f: f == "sp.mes"),
]
_STOP_TRANSITIONS = {
    "ret_menu.mes", "sinarioloot.mes", "advselect.mes", "easy_ending.mes",
    "main.mes", "ending.mes", "end_loop.mes", "omake.mes", "gf.mes", "save.mes",
}


# ---------------------------------------------------------------------------
# MoleBox 4 (STEELBOX) in-memory SPACK extractor using Unicorn
# ---------------------------------------------------------------------------

def unpack_steelbox_mes_files(exe_path: Path) -> dict[str, bytes]:
    """Emulate `Suika ASPLUS CN.exe` MoleBox 4 loader until SPACK mounts and read all `*.mes`."""
    import pefile
    from unicorn import UC_ARCH_X86, UC_HOOK_CODE, UC_MODE_32, Uc
    from unicorn.x86_const import (
        UC_X86_REG_CS, UC_X86_REG_DS, UC_X86_REG_EAX, UC_X86_REG_ECX,
        UC_X86_REG_EIP, UC_X86_REG_ES, UC_X86_REG_ESP, UC_X86_REG_FS,
        UC_X86_REG_GDTR, UC_X86_REG_SS,
    )

    raw_file = exe_path.read_bytes()
    pe = pefile.PE(data=raw_file)
    ib = pe.OPTIONAL_HEADER.ImageBase

    mu = Uc(UC_ARCH_X86, UC_MODE_32)
    mu.mem_map(ib, 0x01000000)
    mu.mem_write(ib, raw_file[:pe.OPTIONAL_HEADER.SizeOfHeaders])
    for sec in pe.sections:
        if sec.SizeOfRawData > 0:
            mu.mem_write(ib + sec.VirtualAddress, raw_file[sec.PointerToRawData : sec.PointerToRawData + sec.SizeOfRawData])

    STACK_BASE = 0x02000000
    mu.mem_map(STACK_BASE, 0x100000)
    ESP = STACK_BASE + 0x80000

    FS_BASE = 0x03000000
    mu.mem_map(FS_BASE, 0x10000)
    PEB, LDR, LDR_ENTRY, PROC_PARAMS = FS_BASE + 0x1000, FS_BASE + 0x2000, FS_BASE + 0x2100, FS_BASE + 0x3000
    SELF_PATH_W, ENV_BLOCK = FS_BASE + 0x4000, FS_BASE + 0x4800
    mu.mem_write(SELF_PATH_W, "C:\\game\\Suika ASPLUS CN.exe\x00".encode("utf-16le"))
    mu.mem_write(ENV_BLOCK, b"\x00\x00\x00\x00")
    mu.mem_write(FS_BASE + 0x00, struct.pack("<I", 0xFFFFFFFF))
    mu.mem_write(FS_BASE + 0x18, struct.pack("<I", FS_BASE))
    mu.mem_write(FS_BASE + 0x30, struct.pack("<I", PEB))
    mu.mem_write(PEB + 0x08, struct.pack("<I", ib))
    mu.mem_write(PEB + 0x0C, struct.pack("<I", LDR))
    mu.mem_write(PEB + 0x10, struct.pack("<I", PROC_PARAMS))
    mu.mem_write(PROC_PARAMS + 0x48, struct.pack("<I", ENV_BLOCK))
    mu.mem_write(LDR + 0x0C, struct.pack("<II", LDR_ENTRY, LDR_ENTRY))
    mu.mem_write(LDR_ENTRY + 0x00, struct.pack("<II", LDR + 0x0C, LDR + 0x0C))
    mu.mem_write(LDR_ENTRY + 0x18, struct.pack("<I", ib))
    mu.mem_write(LDR_ENTRY + 0x28, struct.pack("<I", SELF_PATH_W))

    def gdt_entry(base: int, limit: int, access: int, flags: int) -> bytes:
        e = bytearray(8)
        e[0], e[1] = limit & 0xFF, (limit >> 8) & 0xFF
        e[2], e[3], e[4], e[7] = base & 0xFF, (base >> 8) & 0xFF, (base >> 16) & 0xFF, (base >> 24) & 0xFF
        e[5] = access
        e[6] = ((limit >> 16) & 0xF) | ((flags & 0xF) << 4)
        return bytes(e)

    GDT_ADDR = 0x03008000
    gdt = b"\x00" * 8 + gdt_entry(0, 0xFFFFF, 0x9B, 0xC) + gdt_entry(0, 0xFFFFF, 0x93, 0xC) + gdt_entry(FS_BASE, 0x1000, 0x93, 0xC)
    mu.mem_write(GDT_ADDR, gdt)
    mu.reg_write(UC_X86_REG_GDTR, (0, GDT_ADDR, len(gdt) - 1, 0))
    mu.reg_write(UC_X86_REG_CS, 0x08)
    for r in (UC_X86_REG_DS, UC_X86_REG_SS, UC_X86_REG_ES):
        mu.reg_write(r, 0x10)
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
    mu.mem_map(STUB_BASE, 0x100000)
    mu.mem_map(0x04200000, 0x1000)
    INITTERM_STUB = 0x04200000
    mu.mem_write(INITTERM_STUB, bytes.fromhex("56578b74240c8b7c241039fe730d8b0683c60485c074f3ffd0ebef5f5ec3"))

    api_map: dict[int, str] = {}
    rev_map: dict[str, int] = {}
    stub_idx = [0]

    def add_stub(name: str) -> int:
        if name == "dyn!_initterm":
            return INITTERM_STUB
        if name in rev_map:
            return rev_map[name]
        saddr = STUB_BASE + stub_idx[0] * 16
        mu.mem_write(saddr, b"\xc3")
        api_map[saddr] = name
        rev_map[name] = saddr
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
                return bytes(out)
            out.append(b)
            addr += 1

    def read_wstr(uc: Uc, addr: int) -> str:
        out = bytearray()
        while True:
            w = uc.mem_read(addr, 2)
            if w == b"\x00\x00":
                return out.decode("utf-16le", errors="replace")
            out.extend(w)
            addr += 2

    def make_dummy_dll(base: int, exports: list[str], dll_name: str) -> None:
        exports = sorted(exports)
        mu.mem_map(base, 0x40000)
        mu.mem_write(base + 0x3C, struct.pack("<I", 0x80))
        mu.mem_write(base + 0x80, b"PE\x00\x00")
        mu.mem_write(base + 0x80 + 0x78, struct.pack("<II", 0x200, 0x100))
        n = len(exports)
        eat_rva, ent_rva, eot_rva, str_rva, tramp_base = 0x1000, 0x4000, 0x7000, 0x9000, 0x20000
        mu.mem_write(base + 0x280, dll_name.encode("latin1") + b"\x00")
        mu.mem_write(base + 0x200 + 0x0C, struct.pack("<I", 0x280))
        mu.mem_write(base + 0x200 + 0x10, struct.pack("<6I", 1, n, n, eat_rva, ent_rva, eot_rva))
        cur_str = str_rva
        for idx, fn in enumerate(exports):
            saddr = add_stub(f"dyn!{fn}")
            tramp_rva = tramp_base + idx * 8
            mu.mem_write(base + tramp_rva, b"\xe9" + struct.pack("<i", saddr - (base + tramp_rva + 5)))
            mu.mem_write(base + eat_rva + idx * 4, struct.pack("<I", tramp_rva))
            mu.mem_write(base + ent_rva + idx * 4, struct.pack("<I", cur_str))
            mu.mem_write(base + eot_rva + idx * 2, struct.pack("<H", idx))
            bn = fn.encode("latin1") + b"\x00"
            mu.mem_write(base + cur_str, bn)
            cur_str += len(bn)

    def get_sys_exports(dll_path: str) -> list[str]:
        p = pefile.PE(dll_path, fast_load=True)
        p.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_EXPORT"]])
        return [e.name.decode("latin1") for e in p.DIRECTORY_ENTRY_EXPORT.symbols if e.name]

    make_dummy_dll(0x77800000, get_sys_exports(r"C:\Windows\SysWOW64\kernel32.dll"), "kernel32.dll")
    make_dummy_dll(0x77900000, get_sys_exports(r"C:\Windows\SysWOW64\ntdll.dll"), "ntdll.dll")
    mod_bases = {"kernel32.dll": 0x77800000, "ntdll.dll": 0x77900000, "msvcrt.dll": 0x77700000}
    next_mod_base = [0x77A00000]

    def get_or_load_dll(name: str) -> int:
        k = name.lower()
        if not k.endswith(".dll"):
            k += ".dll"
        if k in mod_bases:
            return mod_bases[k]
        base = next_mod_base[0]
        next_mod_base[0] += 0x40000
        sys_p = os.path.join(r"C:\Windows\SysWOW64", k)
        make_dummy_dll(base, get_sys_exports(sys_p) if os.path.exists(sys_p) else [], k)
        mod_bases[k] = base
        return base

    handles: dict[int, list[Any]] = {}
    tls_slots: dict[int, int] = {}
    next_handle = [0x2001]

    def ret_std(uc: Uc, esp: int, ret: int, eax: int | None, pop_n: int) -> None:
        if eax is not None:
            uc.reg_write(UC_X86_REG_EAX, eax & 0xFFFFFFFF)
        uc.reg_write(UC_X86_REG_ESP, esp + 4 + pop_n * 4)
        uc.reg_write(UC_X86_REG_EIP, ret)

    def hook_code(uc: Uc, addr: int, size: int, user_data: Any) -> None:
        esp = uc.reg_read(UC_X86_REG_ESP)
        ret = struct.unpack("<I", uc.mem_read(esp, 4))[0]
        if addr == 0x4043ED:
            arg0 = struct.unpack("<I", uc.mem_read(esp + 4, 4))[0]
            ret_std(uc, esp, ret, 0x77900000 if arg0 == 0 else 0x77800000, 0)
            return
        if addr == 0x403784:
            _mod, fn_ptr, _hint = struct.unpack("<III", uc.mem_read(esp + 4, 12))
            ret_std(uc, esp, ret, add_stub(f"dyn!{read_cstr(uc, fn_ptr).decode('latin1')}"), 0)
            return
        short = api_map.get(addr, "").split("!")[-1]
        args = struct.unpack("<8I", uc.mem_read(esp + 4, 32))

        if short == "malloc":
            ret_std(uc, esp, ret, alloc(args[0]), 0)
        elif short == "calloc":
            sz = args[0] * args[1]
            p = alloc(sz)
            uc.mem_write(p, b"\x00" * sz)
            ret_std(uc, esp, ret, p, 0)
        elif short == "realloc":
            p = alloc(args[1])
            if args[0]:
                uc.mem_write(p, bytes(uc.mem_read(args[0], min(args[1], 0x10000))))
            ret_std(uc, esp, ret, p, 0)
        elif short == "free":
            ret_std(uc, esp, ret, None, 0)
        elif short == "_msize":
            ret_std(uc, esp, ret, 256, 0)
        elif short in ("memset",):
            uc.mem_write(args[0], bytes([args[1] & 0xFF]) * args[2])
            ret_std(uc, esp, ret, args[0], 0)
        elif short in ("memcpy", "memmove"):
            uc.mem_write(args[0], bytes(uc.mem_read(args[1], args[2])))
            ret_std(uc, esp, ret, args[0], 0)
        elif short == "strcpy":
            uc.mem_write(args[0], read_cstr(uc, args[1]) + b"\x00")
            ret_std(uc, esp, ret, args[0], 0)
        elif short == "strncpy":
            s = read_cstr(uc, args[1])[:args[2]]
            uc.mem_write(args[0], s + b"\x00" * max(0, args[2] - len(s)))
            ret_std(uc, esp, ret, args[0], 0)
        elif short in ("strcmp", "strncmp", "_strcmpi"):
            s1, s2 = read_cstr(uc, args[0]), read_cstr(uc, args[1])
            if short == "strncmp":
                s1, s2 = s1[:args[2]], s2[:args[2]]
            elif short == "_strcmpi":
                s1, s2 = s1.lower(), s2.lower()
            ret_std(uc, esp, ret, 0 if s1 == s2 else (-1 if s1 < s2 else 1), 0)
        elif short == "_strdup":
            s = read_cstr(uc, args[0]) + b"\x00"
            p = alloc(len(s))
            uc.mem_write(p, s)
            ret_std(uc, esp, ret, p, 0)
        elif short == "strrchr":
            s = read_cstr(uc, args[0])
            idx = s.rfind(bytes([args[1] & 0xFF]))
            ret_std(uc, esp, ret, args[0] + idx if idx >= 0 else 0, 0)
        elif short == "wcslen":
            ret_std(uc, esp, ret, len(read_wstr(uc, args[0])), 0)
        elif short == "wcscpy":
            uc.mem_write(args[0], read_wstr(uc, args[1]).encode("utf-16le") + b"\x00\x00")
            ret_std(uc, esp, ret, args[0], 0)
        elif short == "wcscat":
            uc.mem_write(args[0], (read_wstr(uc, args[0]) + read_wstr(uc, args[1])).encode("utf-16le") + b"\x00\x00")
            ret_std(uc, esp, ret, args[0], 0)
        elif short == "wcsncpy":
            s = read_wstr(uc, args[1])[:args[2]]
            b = s.encode("utf-16le") + b"\x00\x00" * max(0, args[2] - len(s))
            uc.mem_write(args[0], b)
            ret_std(uc, esp, ret, args[0], 0)
        elif short in ("wcscmp", "_wcsicmp", "wcsncmp", "_wcsnicmp"):
            s1, s2 = read_wstr(uc, args[0]), read_wstr(uc, args[1])
            if "n" in short:
                s1, s2 = s1[:args[2]], s2[:args[2]]
            if "i" in short:
                s1, s2 = s1.lower(), s2.lower()
            ret_std(uc, esp, ret, 0 if s1 == s2 else (-1 if s1 < s2 else 1), 0)
        elif short == "_wcsdup":
            b = read_wstr(uc, args[0]).encode("utf-16le") + b"\x00\x00"
            p = alloc(len(b))
            uc.mem_write(p, b)
            ret_std(uc, esp, ret, p, 0)
        elif short == "wcsrchr":
            s = read_wstr(uc, args[0])
            idx = s.rfind(chr(args[1]))
            ret_std(uc, esp, ret, args[0] + idx * 2 if idx >= 0 else 0, 0)
        elif short in ("towlower", "tolower"):
            ret_std(uc, esp, ret, ord(chr(args[0]).lower()), 0)
        elif short in ("towupper", "toupper"):
            ret_std(uc, esp, ret, ord(chr(args[0]).upper()), 0)
        elif short in ("isdigit", "iswdigit"):
            ret_std(uc, esp, ret, 1 if ord("0") <= (args[0] & 0xFFFF) <= ord("9") else 0, 0)
        elif short == "iswctype":
            c, mask = args[0] & 0xFFFF, args[1]
            res = int(((mask & 4) and ord("0") <= c <= ord("9")) or ((mask & 8) and c in (9, 10, 11, 12, 13, 32)) or ((mask & 0x103) and c < 128 and chr(c).isalpha()))
            ret_std(uc, esp, ret, res, 0)
        elif short == "wcstol":
            s = read_wstr(uc, args[0]).strip()
            try:
                val = int(s, args[2] or 10)
            except Exception:
                val = 0
            if args[1]:
                uc.mem_write(args[1], struct.pack("<I", args[0] + len(s) * 2))
            ret_std(uc, esp, ret, val, 0)
        elif short == "sprintf":
            fmt = read_cstr(uc, args[1]).decode("latin1")
            if fmt.endswith("f"):
                val = struct.unpack("<d", struct.pack("<II", args[2], args[3]))[0]
                s = (fmt % val).encode("latin1")
            elif fmt == "%s":
                s = read_cstr(uc, args[2])
            else:
                s = (fmt % args[2]).encode("latin1")
            uc.mem_write(args[0], s + b"\x00")
            ret_std(uc, esp, ret, len(s), 0)
        elif short == "sscanf":
            s1 = read_cstr(uc, args[0]).decode("latin1")
            fmt = read_cstr(uc, args[1]).decode("latin1")
            if fmt == "%lf":
                uc.mem_write(args[2], struct.pack("<d", float(s1)))
                ret_std(uc, esp, ret, 1, 0)
            else:
                raise RuntimeError(f"Unsupported sscanf fmt={fmt!r}")
        elif short in ("_initterm", "_adjust_fdiv", "fclose", "fflush", "_wfopen", "_wstat", "time", "ctime"):
            ret_std(uc, esp, ret, -1 if short == "_wstat" else (1700000000 if short in ("time", "ctime") else 0), 0)
        elif short in ("_onexit", "__dllonexit"):
            ret_std(uc, esp, ret, args[0], 0)
        elif short == "VirtualAlloc":
            p = alloc(args[1]) if args[0] == 0 else args[0]
            ret_std(uc, esp, ret, p, 4)
        elif short == "VirtualFree":
            ret_std(uc, esp, ret, 1, 3)
        elif short == "VirtualProtect":
            if args[3]:
                uc.mem_write(args[3], struct.pack("<I", 0x40))
            ret_std(uc, esp, ret, 1, 4)
        elif short == "VirtualQuery":
            uc.mem_write(args[1], struct.pack("<7I", args[0] & ~0xFFF, ib, 0x40, 0x100000, 0x1000, 0x40, 0x1000000))
            ret_std(uc, esp, ret, 28, 3)
        elif short == "NtAllocateVirtualMemory":
            base = struct.unpack("<I", uc.mem_read(args[1], 4))[0]
            sz = struct.unpack("<I", uc.mem_read(args[3], 4))[0]
            p = alloc(sz) if base == 0 else base
            uc.mem_write(args[1], struct.pack("<I", p))
            ret_std(uc, esp, ret, 0, 6)
        elif short == "NtProtectVirtualMemory":
            if args[4]:
                uc.mem_write(args[4], struct.pack("<I", 0x20))
            ret_std(uc, esp, ret, 0, 5)
        elif short == "NtFreeVirtualMemory":
            ret_std(uc, esp, ret, 0, 4)
        elif short in ("LoadLibraryW", "LoadLibraryA", "LoadLibraryExW", "LoadLibraryExA"):
            mod = (read_wstr(uc, args[0]) if short.endswith("W") else read_cstr(uc, args[0]).decode("latin1")).lower()
            ret_std(uc, esp, ret, get_or_load_dll(mod), 3 if "Ex" in short else 1)
        elif short == "GetProcAddress":
            fn = read_cstr(uc, args[1]).decode("latin1") if args[1] > 0x10000 else f"ord_{args[1]}"
            ret_std(uc, esp, ret, add_stub(f"dyn!{fn}"), 2)
        elif short == "LdrGetProcedureAddress":
            if args[1]:
                ln, _ml, buf_p = struct.unpack("<HHI", uc.mem_read(args[1], 8))
                fn = uc.mem_read(buf_p, ln).decode("latin1")
            else:
                fn = f"ord_{args[2]}"
            uc.mem_write(args[3], struct.pack("<I", add_stub(f"dyn!{fn}")))
            ret_std(uc, esp, ret, 0, 4)
        elif short == "LdrLoadDll":
            uc.mem_write(args[3], struct.pack("<I", 0x77600000))
            ret_std(uc, esp, ret, 0, 4)
        elif short == "CreateFileW":
            fn = read_wstr(uc, args[0]).lower()
            if "suika asplus cn.exe" in fn:
                h = next_handle[0]
                next_handle[0] += 1
                handles[h] = [raw_file, 0]
                ret_std(uc, esp, ret, h, 7)
            else:
                ret_std(uc, esp, ret, 0xFFFFFFFF, 7)
        elif short == "SetFilePointer":
            h, dist, method = args[0], struct.unpack("<i", struct.pack("<I", args[1]))[0], args[3]
            buf, pos = handles[h]
            pos = dist if method == 0 else (pos + dist if method == 1 else len(buf) + dist)
            handles[h][1] = pos
            ret_std(uc, esp, ret, pos, 4)
        elif short == "SetFilePointerEx":
            h, method = args[0], args[4]
            dist = struct.unpack("<q", struct.pack("<II", args[1], args[2]))[0]
            buf, pos = handles[h]
            pos = dist if method == 0 else (pos + dist if method == 1 else len(buf) + dist)
            handles[h][1] = pos
            if args[3]:
                uc.mem_write(args[3], struct.pack("<q", pos))
            ret_std(uc, esp, ret, 1, 5)
        elif short == "ReadFile":
            h, buf_ptr, to_read, p_read, _ov = args[:5]
            buf, pos = handles[h]
            chunk = buf[pos : pos + to_read]
            handles[h][1] = pos + len(chunk)
            uc.mem_write(buf_ptr, chunk)
            if p_read:
                uc.mem_write(p_read, struct.pack("<I", len(chunk)))
            ret_std(uc, esp, ret, 1, 5)
        elif short == "GetFileSize":
            ret_std(uc, esp, ret, len(handles[args[0]][0]) if args[0] in handles else 0xFFFFFFFF, 2)
        elif short == "GetFileSizeEx":
            uc.mem_write(args[1], struct.pack("<Q", len(handles[args[0]][0]) if args[0] in handles else 0))
            ret_std(uc, esp, ret, 1, 2)
        elif short == "GetFileInformationByHandle":
            uc.mem_write(args[1], struct.pack("<I", 0x80) + b"\x00" * 32 + struct.pack("<I", len(raw_file)) + b"\x00" * 12)
            ret_std(uc, esp, ret, 1, 2)
        elif short in ("CloseHandle", "GetFileTime", "SetProcessDEPPolicy", "RemoveVectoredExceptionHandler", "SetEvent", "WaitForSingleObject", "HeapFree", "IsValidCodePage", "EncodePointer", "DecodePointer", "TlsFree", "FlsFree", "FlsSetValue", "InitializeCriticalSection", "EnterCriticalSection", "LeaveCriticalSection", "DeleteCriticalSection", "InitializeCriticalSectionAndSpinCount", "LocalFree", "UnmapViewOfFile"):
            pop_map = {"CloseHandle": 1, "GetFileTime": 4, "SetProcessDEPPolicy": 1, "RemoveVectoredExceptionHandler": 1, "SetEvent": 1, "WaitForSingleObject": 2, "HeapFree": 3, "IsValidCodePage": 1, "EncodePointer": 1, "DecodePointer": 1, "TlsFree": 1, "FlsFree": 1, "FlsSetValue": 2, "InitializeCriticalSection": 1, "EnterCriticalSection": 1, "LeaveCriticalSection": 1, "DeleteCriticalSection": 1, "InitializeCriticalSectionAndSpinCount": 2, "LocalFree": 1, "UnmapViewOfFile": 1}
            if short == "GetFileTime":
                for i in (1, 2, 3):
                    if args[i]:
                        uc.mem_write(args[i], struct.pack("<II", 0, 0x01C00000))
            eax_v = args[0] if short in ("EncodePointer", "DecodePointer") else (0 if short == "LocalFree" else 1)
            ret_std(uc, esp, ret, eax_v, pop_map[short])
        elif short in ("CreateFileMappingW", "CreateFileMappingA"):
            ret_std(uc, esp, ret, 0x4001, 6)
        elif short == "MapViewOfFile":
            off = (args[2] << 32) | args[3]
            chunk = raw_file[off:] if args[4] == 0 else raw_file[off : off + args[4]]
            p = alloc(len(chunk))
            uc.mem_write(p, chunk)
            ret_std(uc, esp, ret, p, 5)
        elif short == "HeapCreate":
            ret_std(uc, esp, ret, 0x3001, 3)
        elif short == "GetProcessHeap":
            ret_std(uc, esp, ret, 0x3001, 0)
        elif short == "HeapAlloc":
            p = alloc(args[2])
            if args[1] & 8:
                uc.mem_write(p, b"\x00" * args[2])
            ret_std(uc, esp, ret, p, 3)
        elif short == "HeapReAlloc":
            p = alloc(args[3])
            if args[2]:
                uc.mem_write(p, bytes(uc.mem_read(args[2], min(args[3], 0x10000))))
            ret_std(uc, esp, ret, p, 4)
        elif short in ("GetLastError", "SetLastError", "IsDebuggerPresent", "SetUnhandledExceptionFilter", "GetEnvironmentVariableW", "GetEnvironmentVariableA", "SetErrorMode"):
            pops = {"GetLastError": 0, "SetLastError": 1, "IsDebuggerPresent": 0, "SetUnhandledExceptionFilter": 1, "GetEnvironmentVariableW": 3, "GetEnvironmentVariableA": 3, "SetErrorMode": 1}
            ret_std(uc, esp, ret, 0, pops[short])
        elif short in ("GetCurrentProcess", "GetCurrentProcessId", "GetCurrentThreadId", "GetTickCount", "timeGetTime", "GetACP", "GetOEMCP", "GetDriveTypeW", "GetFileType", "GetStdHandle"):
            vals = {"GetCurrentProcess": (0xFFFFFFFF, 0), "GetCurrentProcessId": (1000, 0), "GetCurrentThreadId": (1001, 0), "GetTickCount": (123456, 0), "timeGetTime": (123456, 0), "GetACP": (936, 0), "GetOEMCP": (936, 0), "GetDriveTypeW": (3, 1), "GetFileType": (1, 1), "GetStdHandle": (0xFFFFFFFF, 1)}
            v, pn = vals[short]
            ret_std(uc, esp, ret, v, pn)
        elif short in ("GetVersionExW", "GetVersionExA"):
            uc.mem_write(args[0] + 4, struct.pack("<3I", 5, 1, 2600))
            ret_std(uc, esp, ret, 1, 1)
        elif short in ("GetStartupInfoW", "GetStartupInfoA"):
            uc.mem_write(args[0], struct.pack("<I", 68) + b"\x00" * 64)
            ret_std(uc, esp, ret, None, 1)
        elif short == "GetModuleFileNameW":
            b = "C:\\game\\Suika ASPLUS CN.exe\x00".encode("utf-16le")
            uc.mem_write(args[1], b[: args[2] * 2])
            ret_std(uc, esp, ret, len(b) // 2 - 1, 3)
        elif short == "GetCommandLineW":
            p = alloc(128)
            uc.mem_write(p, '"C:\\Suika ASPLUS CN.exe"\x00'.encode("utf-16le"))
            ret_std(uc, esp, ret, p, 0)
        elif short in ("GetTempPathW", "GetCurrentDirectoryW", "GetSystemDirectoryW", "GetWindowsDirectoryW"):
            s = {"GetTempPathW": "C:\\Temp\\", "GetCurrentDirectoryW": "C:\\", "GetSystemDirectoryW": "C:\\Windows\\system32", "GetWindowsDirectoryW": "C:\\Windows"}[short]
            b = (s + "\x00").encode("utf-16le")
            buf_p = args[1] if "Temp" in short or "Curr" in short else args[0]
            uc.mem_write(buf_p, b)
            ret_std(uc, esp, ret, len(s), 2)
        elif short in ("GetModuleHandleW", "GetModuleHandleA"):
            val = ib if args[0] == 0 else get_or_load_dll(read_wstr(uc, args[0]) if short.endswith("W") else read_cstr(uc, args[0]).decode("latin1"))
            ret_std(uc, esp, ret, val, 1)
        elif short in ("GetFileAttributesW", "GetFileAttributesA"):
            fn = (read_wstr(uc, args[0]) if short.endswith("W") else read_cstr(uc, args[0]).decode("latin1")).lower()
            ret_std(uc, esp, ret, 0x80 if "suika" in fn else 0xFFFFFFFF, 1)
        elif short in ("GetShortPathNameW", "GetLongPathNameW"):
            b = read_wstr(uc, args[0]).encode("utf-16le") + b"\x00\x00"
            if args[2] > 0 and args[1]:
                uc.mem_write(args[1], b[: args[2] * 2])
            ret_std(uc, esp, ret, len(b) // 2 - 1, 3)
        elif short == "GetFullPathNameW":
            fn = read_wstr(uc, args[0])
            if not (len(fn) >= 2 and fn[1] == ":"):
                fn = "C:\\" + fn.lstrip("\\/")
            uc.mem_write(args[2], (fn.encode("utf-16le") + b"\x00\x00")[: args[1] * 2])
            if args[3]:
                idx = fn.rfind("\\")
                uc.mem_write(args[3], struct.pack("<I", args[2] + (idx + 1) * 2 if idx >= 0 else args[2]))
            ret_std(uc, esp, ret, len(fn), 4)
        elif short == "RtlDosPathNameToNtPathName_U":
            nt = "\\??\\" + read_wstr(uc, args[0]).replace("/", "\\")
            b = nt.encode("utf-16le") + b"\x00\x00"
            p = alloc(len(b))
            uc.mem_write(p, b)
            uc.mem_write(args[1], struct.pack("<HHI", len(b) - 2, len(b), p))
            if args[2]:
                idx = nt.rfind("\\")
                uc.mem_write(args[2], struct.pack("<I", p + (idx + 1) * 2 if idx >= 0 else p))
            ret_std(uc, esp, ret, 1, 4)
        elif short == "RtlInitUnicodeString":
            n = len(read_wstr(uc, args[1])) * 2 if args[1] else 0
            uc.mem_write(args[0], struct.pack("<HHI", n, n + 2 if args[1] else 0, args[1]))
            ret_std(uc, esp, ret, None, 2)
        elif short == "RtlFreeUnicodeString":
            ret_std(uc, esp, ret, None, 1)
        elif short == "RtlNtStatusToDosError":
            ret_std(uc, esp, ret, 0 if args[0] == 0 else 1, 1)
        elif short == "MultiByteToWideChar":
            mb = read_cstr(uc, args[2]) if args[3] == 0xFFFFFFFF else bytes(uc.mem_read(args[2], args[3]))
            w = mb.decode("latin1").encode("utf-16le") + (b"\x00\x00" if args[3] == 0xFFFFFFFF else b"")
            if args[5] > 0 and args[4]:
                uc.mem_write(args[4], w[: args[5] * 2])
            ret_std(uc, esp, ret, len(w) // 2, 6)
        elif short == "WideCharToMultiByte":
            w = read_wstr(uc, args[2]) if args[3] == 0xFFFFFFFF else bytes(uc.mem_read(args[2], args[3] * 2)).decode("utf-16le", errors="replace")
            mb = w.encode("latin1", errors="replace") + (b"\x00" if args[3] == 0xFFFFFFFF else b"")
            if args[5] > 0 and args[4]:
                uc.mem_write(args[4], mb[: args[5]])
            ret_std(uc, esp, ret, len(mb), 8)
        elif short in ("TlsAlloc", "FlsAlloc"):
            idx = len(tls_slots) + 1
            tls_slots[idx] = 0
            ret_std(uc, esp, ret, idx, 0 if short == "TlsAlloc" else 1)
        elif short == "TlsSetValue":
            tls_slots[args[0]] = args[1]
            ret_std(uc, esp, ret, 1, 2)
        elif short in ("TlsGetValue", "FlsGetValue"):
            ret_std(uc, esp, ret, tls_slots.get(args[0], 0), 1)
        elif short == "QueryPerformanceFrequency":
            if args[0]:
                uc.mem_write(args[0], struct.pack("<Q", 10000000))
            ret_std(uc, esp, ret, 1, 1)
        elif short == "QueryPerformanceCounter":
            if args[0]:
                uc.mem_write(args[0], struct.pack("<Q", 12345678))
            ret_std(uc, esp, ret, 1, 1)
        elif short == "GetSystemTimeAsFileTime":
            if args[0]:
                uc.mem_write(args[0], struct.pack("<Q", 0x01C0000000000000))
            ret_std(uc, esp, ret, None, 1)
        elif short in ("InterlockedIncrement", "InterlockedDecrement"):
            val = struct.unpack("<i", uc.mem_read(args[0], 4))[0] + (1 if short == "InterlockedIncrement" else -1)
            uc.mem_write(args[0], struct.pack("<i", val))
            ret_std(uc, esp, ret, val, 1)
        elif short == "InterlockedExchange":
            old = struct.unpack("<I", uc.mem_read(args[0], 4))[0]
            uc.mem_write(args[0], struct.pack("<I", args[1]))
            ret_std(uc, esp, ret, old, 2)
        elif short == "InterlockedCompareExchange":
            old = struct.unpack("<I", uc.mem_read(args[0], 4))[0]
            if old == args[2]:
                uc.mem_write(args[0], struct.pack("<I", args[1]))
            ret_std(uc, esp, ret, old, 3)
        elif short == "OpenProcessToken":
            if args[2]:
                uc.mem_write(args[2], struct.pack("<I", 0x6001))
            ret_std(uc, esp, ret, 1, 3)
        elif short == "GetTokenInformation":
            if args[4]:
                uc.mem_write(args[4], struct.pack("<I", 28))
            if args[2] == 0 or args[3] < 28:
                ret_std(uc, esp, ret, 0, 5)
            else:
                uc.mem_write(args[2], struct.pack("<II", args[2] + 8, 0) + b"\x01\x01\x00\x00\x00\x00\x00\x05\x12\x00\x00\x00")
                ret_std(uc, esp, ret, 1, 5)
        elif short == "ConvertSidToStringSidW":
            p = alloc(32)
            uc.mem_write(p, "S-1-5-18\x00".encode("utf-16le"))
            if args[1]:
                uc.mem_write(args[1], struct.pack("<I", p))
            ret_std(uc, esp, ret, 1, 2)
        elif short in ("RegOpenKeyExW", "RegOpenKeyExA", "RegQueryValueExW", "RegQueryValueExA"):
            ret_std(uc, esp, ret, 2, 5 if "Open" in short else 6)
        elif short == "RegCloseKey":
            ret_std(uc, esp, ret, 0, 1)
        elif short in ("CreateEventW", "CreateEventA"):
            ret_std(uc, esp, ret, 0x5001, 4)
        elif short == "AddVectoredExceptionHandler":
            ret_std(uc, esp, ret, 0x1234, 2)
        elif short == "CreateActCtxW":
            uc.emu_stop()
        else:
            raise RuntimeError(f"Unhandled API during STEELBOX bootstrap: {api_map.get(addr)} ret=0x{ret:x}")

    mu.hook_add(UC_HOOK_CODE, hook_code, begin=STUB_BASE, end=STUB_BASE + 0x100000)
    mu.hook_add(UC_HOOK_CODE, hook_code, begin=0x4043ED, end=0x4043ED)
    mu.hook_add(UC_HOOK_CODE, hook_code, begin=0x403784, end=0x403784)
    mu.mem_write(ESP, struct.pack("<5I", 0xDEADBEEF, ib, 0, 0, 1))
    mu.reg_write(UC_X86_REG_ESP, ESP)
    mu.emu_start(0x403063, 0x403176, count=500000000)

    sp_ptr = struct.unpack("<I", mu.mem_read(0x101896D0, 4))[0]
    arr_ptr, arr_cnt = struct.unpack("<II", mu.mem_read(sp_ptr + 0x28, 8))
    ptrs = struct.unpack(f"<{arr_cnt}I", mu.mem_read(arr_ptr, arr_cnt * 4))
    node_names = {}
    for p in ptrs:
        eb = bytes(mu.mem_read(p, 0x38))
        nptr, nlen = struct.unpack("<II", eb[8:16])
        node_names[p] = bytes(mu.mem_read(nptr, nlen * 2)).decode("utf-16le", errors="replace") if nptr else ""

    mes_files: dict[str, bytes] = {}
    scratch_buf = alloc(0x400000)
    scratch_nread = alloc(16)
    call_ret = 0x04200800
    mu.mem_write(call_ret, b"\xc3")
    sub_esp = STACK_BASE + 0x40000

    for p in ptrs:
        nm = node_names[p]
        if not nm.lower().endswith(".mes"):
            continue
        eb = bytes(mu.mem_read(p, 0x38))
        ntype, sz = struct.unpack("<II", eb[0x28:0x30])
        if (ntype & 0x80000000) or sz == 0:
            continue
        mu.mem_write(sub_esp, struct.pack("<II", call_ret, p))
        mu.reg_write(UC_X86_REG_ESP, sub_esp)
        mu.emu_start(0x1004E2B0, call_ret, count=1000000)
        stream = mu.reg_read(UC_X86_REG_EAX)
        vt = struct.unpack("<I", mu.mem_read(stream, 4))[0]
        read_fn = struct.unpack("<I", mu.mem_read(vt + 0x1C, 4))[0]
        rel_fn = struct.unpack("<I", mu.mem_read(vt, 4))[0]
        buf = alloc(sz) if sz > 0x400000 else scratch_buf
        mu.mem_write(scratch_nread, b"\x00" * 4)
        mu.mem_write(sub_esp, struct.pack("<5I", call_ret, 0, buf, sz, scratch_nread))
        mu.reg_write(UC_X86_REG_ECX, stream)
        mu.reg_write(UC_X86_REG_ESP, sub_esp)
        mu.emu_start(read_fn, call_ret, count=50000000)
        nread = struct.unpack("<I", mu.mem_read(scratch_nread, 4))[0]
        mu.mem_write(sub_esp, struct.pack("<I", call_ret))
        mu.reg_write(UC_X86_REG_ECX, stream)
        mu.reg_write(UC_X86_REG_ESP, sub_esp)
        mu.emu_start(rel_fn, call_ret, count=100000)
        mes_files[nm] = bytes(mu.mem_read(buf, nread))
    return mes_files


# ---------------------------------------------------------------------------
# Circus `.mes` parser & route graph ordering
# ---------------------------------------------------------------------------

def _decode_mes_str(raw: bytes) -> str:
    return bytes((b + 0x20) & 0xFF for b in raw).decode("gbk")


def _clean_text(s: str) -> str:
    s = s.replace("@K", "").replace("<>", "")
    # Line-wrap inside one textbox: join cleanly without adding spaces
    s = s.replace("\\n\u3000", "").replace("\n\u3000", "")
    s = s.replace("\\n", "").replace("\n", "")
    return s.strip("\u3000 \t\r")


def parse_mes(data: bytes) -> tuple[list[dict[str, str]], list[str]]:
    """Parse one Circus `.mes` buffer into `(records, next_script_names)`."""
    n = struct.unpack("<I", data[:4])[0]
    offs = struct.unpack(f"<{n}I", data[4 : 4 + 4 * n])
    code = data[4 + 4 * n :]

    transitions: list[str] = []
    for m in re.finditer(rb"[\x00-\x1f]\x35([A-Za-z0-9_]{2,20})\x00", code):
        tgt = m.group(1).decode("ascii") + ".mes"
        if tgt not in transitions:
            transitions.append(tgt)

    raw_events: list[tuple[str, str, str, int]] = []  # (etype, spk, txt, wait)
    for i, off in enumerate(offs):
        end_b = offs[i + 1] if i + 1 < n else len(code)
        p = off
        op = code[p]
        if op == 0x08:
            p += 3
            while p < end_b and code[p] == 0x44:
                z1 = code.index(0, p + 1)
                p = z1 + 1
                if p < end_b and code[p] == 0x4C:
                    z2 = code.index(0, p + 1)
                    opt = _clean_text(_decode_mes_str(code[p + 1 : z2]))
                    if opt.startswith("○"):
                        opt = opt[1:].strip()
                    if opt:
                        raw_events.append(("choice", "", opt, 1))
                    p = z2 + 1
            continue
        if op not in (0x34, 0x4A, 0x4B):
            continue

        cur_spk = ""
        lines_in_block: list[tuple[str, str]] = []
        while p < end_b and code[p] in (0x34, 0x4A, 0x4B):
            sub = code[p]
            z = code.index(0, p + 1)
            if sub == 0x4A:
                val = _decode_mes_str(code[p + 1 : z])
                # Two lines in 00703_05.mes accidentally tagged narration with 0x4a.
                if len(val.strip("\u3000 ")) > 10 or val.startswith("\u3000"):
                    t = _clean_text(val)
                    if t:
                        lines_in_block.append((cur_spk, t))
                else:
                    cur_spk = val.strip("\u3000 ")
            elif sub == 0x4B:
                t = _clean_text(_decode_mes_str(code[p + 1 : z]))
                if t:
                    # 00703_05.mes swapped 0x4a/0x4b on one speaker line ('无名少女' before next quote)
                    if not cur_spk and t in ("无名少女", "少女", "宏", "伊月", "小夜", "沙耶香", "美绘", "透子", "茜"):
                        cur_spk = t
                    else:
                        lines_in_block.append((cur_spk, t))
                        cur_spk = ""
            p = z + 1
        wait = 0 if (p + 2 <= end_b and code[p : p + 2] == b"\x07\x00") else 1
        for k, (sp, tx) in enumerate(lines_in_block):
            w = wait if k == len(lines_in_block) - 1 else 1
            raw_events.append(("line", sp, tx, w))

    # Merge wait==0 line continuations cleanly.
    recs: list[dict[str, str]] = []
    pending_spk = ""
    pending_buf = ""
    pending_is_speech = False

    def flush() -> None:
        nonlocal pending_spk, pending_buf, pending_is_speech
        if pending_buf:
            kind = "speech" if (pending_spk or pending_is_speech or pending_buf.startswith(("「", "『"))) else "narration"
            recs.append({"kind": kind, "speaker": pending_spk, "text": pending_buf})
        pending_spk = ""
        pending_buf = ""
        pending_is_speech = False

    for etype, spk, txt, wait in raw_events:
        if etype == "choice":
            flush()
            recs.append({"kind": "choice", "speaker": "", "text": txt})
            continue

        starts_quote = txt.startswith(("「", "『"))
        unclosed_quote = (
            pending_buf.startswith("「") and "」" not in pending_buf
        ) or (pending_buf.startswith("『") and "』" not in pending_buf)
        can_join = bool(pending_buf) and not spk and (unclosed_quote or (not pending_is_speech and not starts_quote))

        if can_join:
            pending_buf += txt
        else:
            flush()
            pending_spk = spk
            pending_buf = txt
            pending_is_speech = bool(spk or starts_quote)

        if wait == 1:
            flush()
    flush()
    return recs, transitions


def build_tree(mes_files: dict[str, bytes]) -> dict[str, Any]:
    parsed: dict[str, list[dict[str, str]]] = {}
    edges: dict[str, list[str]] = {}
    lower_to_name = {fn.lower(): fn for fn in mes_files}

    for fn, data in sorted(mes_files.items()):
        if fn.lower() == "sp.mes.bak":
            continue
        recs, tgts = parse_mes(data)
        if recs:
            parsed[fn] = recs
        edges[fn] = [lower_to_name[t.lower()] for t in tgts if t.lower() in lower_to_name]

    used: set[str] = set()
    records: list[dict[str, Any]] = []
    part_idx = 0
    sec_idx = 0

    for part_title, entries, filt in PARTS_SPEC:
        part_idx += 1
        records.append({
            "kind": "part",
            "speaker": "",
            "text": part_title,
            "anchor": f"part-part_{part_idx:03d}",
        })
        ordered: list[str] = []
        q = collections.deque([lower_to_name[e.lower()] for e in entries if e.lower() in lower_to_name])
        seen_local: set[str] = set()
        while q:
            cur = q.popleft()
            if cur in seen_local or cur in used:
                continue
            if cur.lower() in _STOP_TRANSITIONS:
                continue
            if not filt(cur):
                continue
            seen_local.add(cur)
            ordered.append(cur)
            for nxt in edges.get(cur, []):
                if nxt not in seen_local and nxt not in used and filt(nxt):
                    q.append(nxt)
        # Include any unreachable branches belonging to this chapter in filename/date order.
        for fn in sorted(parsed):
            if fn not in used and fn not in seen_local and filt(fn):
                ordered.append(fn)

        for fn in ordered:
            if fn not in parsed:
                continue
            used.add(fn)
            sec_idx += 1
            records.append({
                "kind": "section",
                "speaker": "",
                "text": f"【第{sec_idx:03d}景　{fn[:-4]}】",
                "anchor": f"node-n_{sec_idx:05d}",
                "role": "branch_item",
            })
            records.extend(parsed[fn])

    missing = sorted(set(parsed) - used)
    if missing:
        raise RuntimeError(f"Unplaced prose scripts ({len(missing)}): {missing[:10]}")

    body = [r for r in records if r["kind"] in ("speech", "narration", "choice")]
    joined = "".join(r["text"] for r in body)
    n_chars = len(joined)
    kana = sum(1 for c in joined if "\u3040" <= c <= "\u30ff")
    han = sum(1 for c in joined if "\u4e00" <= c <= "\u9fff")
    latin = sum(1 for c in joined if c.isascii() and c.isalpha())

    return {
        "root": "046-Suika-tree",
        "file": "Suika ASPLUS CN.exe",
        "codec": "gbk",
        "engine": "circus",
        "tag": "熟肉",
        "note": (
            f"从 Suika ASPLUS CN.exe（MoleBox 4 / STEELBOX SPACK 虚拟文件系统）提取 "
            f"{sec_idx} 个简体中文脚本（{part_idx} 部），解析 -0x20 偏移 Circus `.mes` 字节码"
            f"（0x4a 说话人 / 0x4b 正文 / 0x4c 选项），去除冗余备份 sp.mes.bak 与系统菜单脚本。"
        ),
        "stats": {
            "records": len(body),
            "chars": n_chars,
            "speech": sum(1 for r in body if r["kind"] == "speech"),
            "narration": sum(1 for r in body if r["kind"] == "narration"),
            "choice": sum(1 for r in body if r["kind"] == "choice"),
            "speakers": len({r["speaker"] for r in body if r["speaker"]}),
            "kana_ratio": round(kana / max(n_chars, 1), 3),
            "han_ratio": round(han / max(n_chars, 1), 3),
            "latin_ratio": round(latin / max(n_chars, 1), 3),
            "tag": "熟肉",
        },
        "records": records,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe", type=Path, default=DEFAULT_EXE)
    ap.add_argument("--vfs-dir", type=Path, default=None, help="Optional already-extracted VFS root containing AdvData/MES/*.mes")
    ap.add_argument("-o", "--out", type=Path, default=OUT_JSON)
    args = ap.parse_args()

    if args.vfs_dir:
        mes_dir = args.vfs_dir / "AdvData" / "MES"
        if not mes_dir.is_dir():
            mes_dir = args.vfs_dir
        mes_files = {p.name: p.read_bytes() for p in sorted(mes_dir.glob("*.mes"))}
    else:
        print(f"Unpacking SPACK from {args.exe} ...")
        mes_files = unpack_steelbox_mes_files(args.exe)

    print(f"Loaded {len(mes_files)} .mes files; building tree ...")
    tree = build_tree(mes_files)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(tree, ensure_ascii=False, indent=1), encoding="utf-8")
    st = tree["stats"]
    print(f"Wrote {args.out}: recs={st['records']} chars={st['chars']} "
          f"speech={st['speech']} nar={st['narration']} choice={st['choice']} spk={st['speakers']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
