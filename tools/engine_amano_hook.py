#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Run the *unpacked* ef_fd image in unicorn with API stubs and watch crypto.

The `Amano` shell is a plain LZMA packer, but its stub does not jump straight to
the game: the decompressed image contains the packer's stage-2 loader at rva
0x99da5 (relocation of the decompressed image, import resolution through the two
imports it kept: `effd_sc.dll!GetModuleHandleA` / `GetProcAddress`) plus the real
program.  `effd_sc.dll` is the Chinese patch's kernel32 proxy, so resolving
through it is normal.

This tool:

  * builds the not-yet-unpacked image and runs the stub (LZMA + E8/E9 fix),
  * keeps going past 0x99da5 with two hand-written stubs on the IAT slots
    0x14b104 / 0x14b108 (GetModuleHandleA / GetProcAddress) so the stage-2
    resolver can populate the real IAT with our per-name stubs,
  * implements a small kernel32/user32/advapi32 subset (heap, file, registry),
  * hooks the crypto primitives and logs the key material they are given:
       0x1b28b RC4 KSA        -> key ptr / key len / key bytes
       0x1b327 RC4 PRGA
       0x1aed2 RC4 string decrypt(or)   -> (str, key ptr, key len)
       0x1a32f Blowfish key schedule    -> key object bytes
       0x1a4b8 Blowfish decryptBuf      -> data ptr/len + key object bytes
       0x19ff9 Array<byte>::set         -> src/len and resulting heap buffer
  * watches writes into 0xbb150..0xbb2c0 (the 0x140-byte block the PAZ object
    copies its 32-byte index/data keys from) -- if the runtime decrypts it in
    place we see it happen and dump the plaintext.

usage:  python tools/engine_amano_hook.py run [--max 400000000] [--keep]
        python tools/engine_amano_hook.py replay <image.bin>   # start at 0x99da5
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

import pefile
from unicorn import (UC_ARCH_X86, UC_HOOK_CODE, UC_HOOK_MEM_WRITE, UC_MODE_32, Uc,
                     UcError)
from unicorn.x86_const import (UC_X86_REG_EAX, UC_X86_REG_EBP, UC_X86_REG_EBX,
                               UC_X86_REG_ECX, UC_X86_REG_EDI, UC_X86_REG_EDX,
                               UC_X86_REG_EFLAGS, UC_X86_REG_EIP, UC_X86_REG_ESI,
                               UC_X86_REG_ESP)

HERE = Path(__file__).resolve().parent
EXE = Path(r"F:\Galgame\_extract\085-Ef A Fairy Tale of the Two"
           r"\天使的日曜日(精简版)（高质量）\ef_fd_cn.exe")
GAMEDIR = EXE.parent
IMG_OUT = HERE.parent / "out" / "085_ef" / "image_hook.bin"

PAGE = 0x1000
BASE = 0x400000
STACK_TOP = 0x14000000
STACK_SIZE = 0x04000000
HEAP = 0x20000000
HEAP_SIZE = 0x08000000
STUB = 0x50000000
STUB_SIZE = 0x00020000
DATA = 0x60000000  # scratch for strings

# shell stage 2
STAGE2 = 0x99DA5
STUB_LO, STUB_HI = 0x14B000, 0x14BE2A
KEYLO, KEYHI = 0xBB150, 0xBB2C0

RC4_KSA, RC4_PRGA, RC4_STR = 0x1B28B, 0x1B327, 0x1AED2
BF_INIT, BF_BUF, ARR_SET = 0x1A32F, 0x1A4B8, 0x19FF9

# ---------------------------------------------------------------- arg counts
ARGC: dict[str, int] = {
    "GetModuleHandleA": 4, "GetModuleHandleW": 4, "GetProcAddress": 8,
    "LoadLibraryA": 4, "LoadLibraryW": 4, "GetModuleFileNameA": 12,
    "GetModuleFileNameW": 12, "GetCommandLineA": 0, "GetCommandLineW": 0,
    "GetStartupInfoA": 4, "GetVersion": 0, "GetVersionExA": 4,
    "GetLastError": 0, "SetLastError": 4, "GetACP": 0, "GetOEMCP": 0,
    "GetCPInfo": 8, "IsBadReadPtr": 8, "IsBadWritePtr": 8, "IsBadCodePtr": 4,
    "GetStdHandle": 4, "SetHandleCount": 4, "GetFileType": 4,
    "HeapCreate": 12, "HeapDestroy": 4, "HeapAlloc": 12, "HeapFree": 12,
    "HeapReAlloc": 16, "HeapSize": 12, "GetProcessHeap": 0,
    "VirtualAlloc": 16, "VirtualFree": 12, "VirtualProtect": 16,
    "VirtualQuery": 12, "Sleep": 4, "GetTickCount": 0, "timeGetTime": 0,
    "QueryPerformanceCounter": 4, "QueryPerformanceFrequency": 4,
    "CreateFileA": 28, "CreateFileW": 28, "ReadFile": 20, "WriteFile": 20,
    "CloseHandle": 4, "SetFilePointer": 16, "GetFileSize": 8,
    "GetFileAttributesA": 4, "GetFileAttributesW": 4, "SetFileAttributesA": 8,
    "DeleteFileA": 4, "MoveFileA": 8, "CopyFileA": 12,
    "GetCurrentDirectoryA": 8, "SetCurrentDirectoryA": 4,
    "CreateDirectoryA": 8, "RemoveDirectoryA": 4,
    "FindFirstFileA": 8, "FindNextFileA": 8, "FindClose": 4,
    "FindFirstFileW": 8, "FindNextFileW": 8,
    "MultiByteToWideChar": 24, "WideCharToMultiByte": 28,
    "GetTimeZoneInformation": 4, "GetLocalTime": 4, "GetSystemTime": 4,
    "GetSystemInfo": 4, "GlobalAlloc": 8, "GlobalFree": 4, "GlobalLock": 4,
    "RegOpenKeyExA": 20, "RegOpenKeyExW": 20, "RegQueryValueExA": 24,
    "RegQueryValueExW": 24, "RegCloseKey": 4, "RegCreateKeyExA": 28,
    "RegSetValueExA": 24, "RegDeleteKeyA": 8,
    "MessageBoxA": 16, "MessageBoxW": 16, "GetDC": 4, "DeleteDC": 4,
    "ReleaseDC": 8, "CoInitialize": 4, "CoUninitialize": 0,
    "DirectDrawCreateEx": 16, "SHGetMalloc": 4, "ImmGetContext": 4,
    "ImmReleaseContext": 8, "VerQueryValueA": 16, "timeSetEvent": 24,
    "MakeSureDirectoryPathExists": 4, "GetFullPathNameA": 16,
    "GetShortPathNameA": 12, "lstrlenA": 4, "lstrcmpA": 8, "lstrcmpiA": 8,
    "lstrcpyA": 8, "lstrcpynA": 12, "lstrcatA": 8, "GetEnvironmentVariableA": 12,
    "GetCurrentProcess": 0, "GetCurrentThreadId": 0, "GetCurrentProcessId": 0,
    "TerminateProcess": 8, "ExitProcess": 4, "SetUnhandledExceptionFilter": 4,
    "UnhandledExceptionFilter": 4, "RaiseException": 16,
    "GetSystemDirectoryA": 8, "GetWindowsDirectoryA": 8,
    "WritePrivateProfileStringA": 16, "GetPrivateProfileStringA": 24,
    "GetPrivateProfileIntA": 16, "WritePrivateProfileStructA": 24,
    "OutputDebugStringA": 4, "LocalAlloc": 8, "LocalFree": 4, "LocalLock": 4,
    "MulDiv": 12, "WideCharToMultiByte": 28, "SetEndOfFile": 4,
    "FlushFileBuffers": 4, "DeviceIoControl": 28, "GetDriveTypeA": 4,
    "GetVolumeInformationA": 28, "CreateEventA": 16, "WaitForSingleObject": 8,
    "SetEvent": 4, "ResetEvent": 4, "CreateThread": 24, "GetExitCodeThread": 8,
    "ResumeThread": 4, "SuspendThread": 4, "GetThreadPriority": 4,
    "SetThreadPriority": 8, "TlsAlloc": 0, "TlsFree": 4, "TlsSetValue": 8,
    "TlsGetValue": 4, "GetModuleHandleExA": 12, "LoadLibraryExA": 12,
    "FreeLibrary": 4, "GetSystemMetrics": 4, "GetDeviceCaps": 8,
    "EnumDisplaySettingsA": 12, "ChangeDisplaySettingsA": 8,
    "GetKeyState": 4, "GetAsyncKeyState": 4, "GetKeyboardState": 4,
    "SetCursorPos": 8, "ShowCursor": 4, "ClipCursor": 4, "GetCursorPos": 4,
    "SetCapture": 4, "ReleaseCapture": 0, "SetTimer": 16, "KillTimer": 8,
    "PeekMessageA": 20, "DispatchMessageA": 4, "TranslateMessage": 4,
    "PostQuitMessage": 4, "DefWindowProcA": 16, "RegisterClassA": 4,
    "CreateWindowExA": 48, "DestroyWindow": 4, "ShowWindow": 8,
    "UpdateWindow": 4, "GetMessageA": 16, "PostMessageA": 16, "SendMessageA": 16,
    "GetClientRect": 8, "GetWindowRect": 8, "ScreenToClient": 8,
    "ClientToScreen": 8, "LoadIconA": 8, "LoadCursorA": 8, "SetWindowPos": 28,
    "GetSystemMenu": 8, "GetMenu": 4, "AdjustWindowRect": 12,
    "AddFontResourceExW": 12, "GetGlyphOutlineW": 28, "SelectObject": 8,
    "GetTextMetricsW": 8, "DeleteObject": 4, "CreateFontIndirectW": 4,
    "CreateCompatibleDC": 4, "CreateDIBSection": 24, "BitBlt": 36,
    "StretchBlt": 44, "GetDIBits": 24, "SetDIBitsToDevice": 44,
    "TextOutA": 20, "GetTextExtentPoint32A": 16,
}


def rva_to_off(pe: pefile.PE, rva: int) -> int | None:
    for s in pe.sections:
        if s.VirtualAddress <= rva < s.VirtualAddress + max(s.Misc_VirtualSize, s.SizeOfRawData):
            return s.PointerToRawData + (rva - s.VirtualAddress)
    return None


class Emu:
    def __init__(self, image: bytes | None = None, base: int = BASE):
        self.base = base
        self.pe = pefile.PE(data=EXE.read_bytes())
        self.size = self.pe.OPTIONAL_HEADER.SizeOfImage
        self.uc = Uc(UC_ARCH_X86, UC_MODE_32)
        self.log: list[str] = []
        self.stub_names: dict[str, int] = {}
        self.nstub = 0
        self.ninstr = 0
        self.heap_off = 0
        self.alloc: dict[int, int] = {}
        self.files: dict[int, dict] = {}
        self.stopped_for = ""
        self.trace_n = int(__import__("os").environ.get("DSH_TRACE", "0"))
        self.seen_api: set[str] = set()
        uc = self.uc
        uc.mem_map(base, (self.size + PAGE - 1) & ~(PAGE - 1))
        if image is None:
            image = self.build()
        uc.mem_write(base, bytes(image[:self.size]))
        uc.mem_map(STACK_TOP - STACK_SIZE, STACK_SIZE)
        uc.reg_write(UC_X86_REG_ESP, STACK_TOP - 0x100)
        uc.mem_map(HEAP, HEAP_SIZE)
        uc.mem_map(STUB, STUB_SIZE)
        uc.mem_write(STUB, b"\xc3" * STUB_SIZE)
        uc.mem_map(DATA, PAGE)
        self.write_str(DATA + 0x100, b"ef_fd_cn.exe")
        self.install_handlers()

    # ------------------------------------------------------------------ image
    def build(self) -> bytearray:
        data = EXE.read_bytes()
        self.pe = pefile.PE(data=data)
        img = bytearray(self.size)
        img[:0x400] = data[:0x400]
        for s in self.pe.sections:
            n = min(s.SizeOfRawData, max(s.Misc_VirtualSize, s.SizeOfRawData))
            src = data[s.PointerToRawData:s.PointerToRawData + n]
            img[s.VirtualAddress:s.VirtualAddress + len(src)] = src
        return img

    # ------------------------------------------------------------------ memory
    def rd(self, a: int, n: int) -> bytes:
        try:
            return bytes(self.uc.mem_read(a, n))
        except UcError:
            return b""

    def wr(self, a: int, b: bytes) -> None:
        try:
            self.uc.mem_write(a, b)
        except UcError:
            pass

    def u32(self, a: int) -> int:
        b = self.rd(a, 4)
        return struct.unpack("<I", b)[0] if len(b) == 4 else 0

    def wr32(self, a: int, v: int) -> None:
        self.wr(a, struct.pack("<I", v & 0xFFFFFFFF))

    def write_str(self, a: int, s: bytes) -> None:
        self.wr(a, s + b"\0")

    def cstr(self, a: int, n: int = 260) -> bytes:
        b = self.rd(a, n)
        return b.split(b"\0")[0]

    def alloc_mem(self, n: int, zero: bool = True) -> int:
        n = (n + 0xF) & ~0xF
        if n <= 0:
            n = 0x10
        if self.heap_off + n > HEAP_SIZE:
            return 0
        p = HEAP + self.heap_off
        self.heap_off += n
        self.alloc[p] = n
        if zero:
            self.wr(p, b"\0" * n)
        return p

    # ------------------------------------------------------------------ stubs
    def stub_for(self, name: str) -> int:
        if name in self.stub_names:
            return self.stub_names[name]
        addr = STUB + self.nstub * 0x10
        self.nstub += 1
        self.stub_names[name] = addr
        return addr

    def install_handlers(self) -> None:
        uc = self.uc
        uc.hook_add(UC_HOOK_CODE, self.on_stub, begin=STUB, end=STUB + STUB_SIZE - 1)
        # the shell kept a 13-entry import table; stage 2 resolves *itself*
        # through those slots, so every one of them must point at a stub
        self.shell_iats: list[tuple[int, str]] = []
        for mod in self.pe.DIRECTORY_ENTRY_IMPORT:
            ft = mod.struct.FirstThunk
            for i, imp in enumerate(mod.imports):
                nm = (imp.name or b"ord%d" % imp.ordinal).decode("latin1")
                slot = ft + i * 4
                self.shell_iats.append((slot, nm))
                self.wr32(slot, self.stub_for(nm))
        uc.hook_add(UC_HOOK_MEM_WRITE, self.on_keywrite, begin=KEYLO, end=KEYHI - 1)
        uc.hook_add(UC_HOOK_CODE, self.on_crypto, begin=RC4_KSA, end=RC4_KSA + 0x10)

    # ------------------------------------------------------------------ hooks
    def on_keywrite(self, uc, access, addr, size, value, _ud) -> None:
        cur = self.rd(addr, size)
        self.logline("KEYWRITE %06x <- %s (was %s)" % (addr, cur.hex(), value.to_bytes(size, "little").hex() if isinstance(value, int) else value))

    def logline(self, s: str) -> None:
        if len(self.log) < 400:
            self.log.append(s)

    def on_stub(self, uc, addr, size, _ud) -> None:
        idx = (addr - STUB) // 0x10
        name = next((k for k, v in self.stub_names.items() if v == STUB + idx * 0x10), "?")
        esp = uc.reg_read(UC_X86_REG_ESP)
        ret = self.u32(esp)
        nargs = ARGC.get(name, 0)
        if name not in self.seen_api:
            self.seen_api.add(name)
            if name not in ARGC:
                self.logline("API? %s (unknown argc, caller=%06x)" % (name, ret - self.base))
        val = self.api(name, [self.u32(esp + 4 + 4 * i) for i in range(nargs // 4)])
        uc.reg_write(UC_X86_REG_EAX, val & 0xFFFFFFFF)
        self.wr32(esp + nargs, ret)
        uc.reg_write(UC_X86_REG_ESP, esp + nargs)

    def on_crypto(self, uc, addr, size, _ud) -> None:
        if addr != RC4_KSA:
            return
        esp = uc.reg_read(UC_X86_REG_ESP)
        keyptr, keylen = self.u32(esp + 4), self.u32(esp + 8)
        if keylen < 1:
            keylen = len(self.cstr(keyptr, 256))
        kb = self.rd(keyptr, min(keylen, 64))
        self.logline("KSA key@%08x len=%d %s" % (keyptr, keylen, kb.hex()))

    # ------------------------------------------------------------------- APIs
    def api(self, name: str, a: list[int]) -> int:
        base = self.base
        if name in ("GetModuleHandleA", "GetModuleHandleW"):
            p = a[0]
            if not p:
                return base
            s = self.cstr(p).lower()
            if s.endswith(b".dll"):
                return 0x10000000 + (sum(s) & 0xFF)
            return base
        if name in ("GetProcAddress",):
            p = a[1]
            if not p:
                return 0
            nm = self.cstr(p).decode("latin1")
            if a[0] == base:
                # the exe asking for its own export -> its own base
                return base
            return self.stub_for(nm)
        if name in ("LoadLibraryA", "LoadLibraryW", "LoadLibraryExA"):
            return 0x10000000 + (sum(self.cstr(a[0]).lower()) & 0xFF)
        if name == "GetModuleFileNameA":
            buf, sz = a[1], a[2]
            s = b"ef_fd_cn.exe"[: max(sz - 1, 0)]
            self.wr(buf, s + b"\0")
            return len(s)
        if name in ("GetCommandLineA", "GetCommandLineW"):
            return DATA + 0x100
        if name == "GetStartupInfoA":
            self.wr(a[0], b"\0" * 68)
            return 0
        if name in ("GetVersion",):
            return 0x0A280105
        if name in ("GetACP", "GetOEMCP"):
            return 932
        if name == "GetCPInfo":
            self.wr(a[1], b"\x01" + b"\0" * 3 + b"\x00" * 40)
            return 1
        if name in ("IsBadReadPtr", "IsBadWritePtr", "IsBadCodePtr"):
            return 0
        if name in ("GetStdHandle",):
            return 0x100 + (a[0] & 3)
        if name == "SetHandleCount":
            return a[0]
        if name == "GetFileType":
            return 1
        if name in ("HeapCreate",):
            return 0x30000000
        if name in ("HeapDestroy",):
            return 1
        if name == "GetProcessHeap":
            return 0x30000000
        if name == "HeapAlloc":
            return self.alloc_mem(a[2] if len(a) > 2 else 0x100)
        if name == "HeapFree":
            return 1
        if name == "HeapReAlloc":
            newp = self.alloc_mem(a[3])
            old = self.alloc.get(a[2], 0)
            if newp and a[2]:
                self.wr(newp, self.rd(a[2], min(old, a[3])))
            return newp
        if name == "HeapSize":
            return self.alloc.get(a[2], 0)
        if name == "VirtualAlloc":
            if a[0]:
                return a[0]
            return self.alloc_mem(a[1] or 0x1000)
        if name in ("VirtualFree", "VirtualProtect", "VirtualQuery"):
            return 1
        if name in ("Sleep", "ExitProcess", "TerminateProcess"):
            if name != "Sleep":
                self.stopped_for = "ExitProcess"
                self.uc.emu_stop()
            return 0
        if name in ("GetTickCount", "timeGetTime"):
            return self.ninstr & 0xFFFFFF
        if name in ("CreateFileA", "CreateFileW"):
            path = self.cstr(a[0])
            return self.open_file(path)
        if name == "ReadFile":
            h, buf, n, got = a[0], a[1], a[2], a[3]
            f = self.files.get(h)
            if not f:
                self.wr32(got, 0)
                return 0
            chunk = f["data"][f["pos"]:f["pos"] + n]
            f["pos"] += len(chunk)
            self.wr(buf, chunk)
            if got:
                self.wr32(got, len(chunk))
            return 1
        if name == "WriteFile":
            if a[3]:
                self.wr32(a[3], a[2])
            return 1
        if name == "SetFilePointer":
            f = self.files.get(a[0])
            if not f:
                return 0xFFFFFFFF
            dist = a[1] if a[1] < 0x80000000 else a[1] - 0x100000000
            meth = a[3]
            newpos = dist + (0 if meth == 0 else (f["pos"] if meth == 1 else len(f["data"])))
            f["pos"] = max(0, min(newpos, len(f["data"])))
            return f["pos"]
        if name == "GetFileSize":
            f = self.files.get(a[0])
            sz = len(f["data"]) if f else 0
            if a[1]:
                self.wr32(a[1], 0)
            return sz
        if name == "GetFileAttributesA":
            p = GAMEDIR / self.cstr(a[0]).decode("latin1", "replace")
            return 0x20 if p.exists() else 0xFFFFFFFF
        if name in ("SetFileAttributesA", "DeleteFileA", "MoveFileA", "CopyFileA"):
            return 1
        if name == "CloseHandle" or name.startswith("CloseHandle"):
            return 1
        if name in ("RegOpenKeyExA", "RegOpenKeyExW"):
            if a[4]:
                self.wr32(a[4], 0x40000001)
            return 0
        if name in ("RegQueryValueExA", "RegQueryValueExW"):
            # pretend the machine has no SerialCode: the game falls back to its
            # built-in check
            return 2
        if name == "RegCloseKey":
            return 0
        if name in ("RegCreateKeyExA", "RegSetValueExA", "RegDeleteKeyA"):
            return 0
        if name in ("MessageBoxA", "MessageBoxW"):
            self.logline("MSGBOX %r" % self.cstr(a[1], 512))
            return 1
        if name in ("GetDC",):
            return 0x50000001
        if name in ("DeleteDC", "ReleaseDC"):
            return 1
        if name in ("CoInitialize", "CoUninitialize"):
            return 0
        if name == "DirectDrawCreateEx":
            self.logline("DDRAW called")
            return 0x80004005
        if name in ("SHGetMalloc", "ImmGetContext", "ImmReleaseContext"):
            return 0
        if name == "timeSetEvent":
            return 1
        if name == "MakeSureDirectoryPathExists":
            return 1
        if name == "VerQueryValueA":
            return 0
        if name in ("GetLocalTime", "GetSystemTime"):
            self.wr(a[0], b"\0" * 16)
            self.wr(a[0], struct.pack("<8H", 2026, 11, 4, 29, 22, 0, 0, 0))
            return 0
        if name == "GetTimeZoneInformation":
            self.wr(a[0], b"\0" * 172)
            return 0
        if name in ("GetCurrentProcess", "GetCurrentThreadId", "GetCurrentProcessId"):
            return 0x7FFFFFFF
        if name in ("GetSystemInfo",):
            self.wr(a[0], b"\0" * 64)
            return 0
        if name in ("MultiByteToWideChar", "WideCharToMultiByte"):
            return 0
        if name in ("OutputDebugStringA",):
            return 0
        if name in ("lstrlenA",):
            return len(self.cstr(a[0], 4096))
        if name in ("lstrcmpA", "lstrcmpiA"):
            return 0
        if name in ("lstrcpyA", "lstrcpynA"):
            s = self.cstr(a[1], 4096)
            self.write_str(a[0], s)
            return a[0]
        if name in ("GetCurrentDirectoryA",):
            self.write_str(a[0], str(GAMEDIR).encode("mbcs", "replace"))
            return 1
        if name in ("SetCurrentDirectoryA", "CreateDirectoryA", "RemoveDirectoryA"):
            return 1
        if name in ("FindFirstFileA", "FindFirstFileW", "FindNextFileA", "FindNextFileW"):
            return 0xFFFFFFFF
        if name == "FindClose":
            return 1
        return 0

    def open_file(self, path: bytes) -> int:
        s = path.decode("latin1", "replace").lstrip("\\/")
        cands = [GAMEDIR / s, GAMEDIR / Path(s).name, Path(s)]
        for c in cands:
            try:
                if c.is_file():
                    h = 0x200 + len(self.files)
                    self.files[h] = {"data": c.read_bytes(), "pos": 0, "path": str(c)}
                    self.logline("OPEN %s -> %s" % (s, c.name))
                    return h
            except OSError:
                continue
        self.logline("OPEN-FAIL %r" % s)
        return 0xFFFFFFFF

    # -------------------------------------------------------------------- run
    def run(self, start: int, max_instr: int = 400_000_000, stop_at: int = 0) -> None:
        uc = self.uc
        self.next_stop = stop_at
        state = {"last": 0}

        def on_code(u, addr, size, _ud):
            self.ninstr += 1
            rva = addr - self.base
            state["last"] = rva
            if rva == STAGE2 and self.ninstr > 1000:
                pass
            if stop_at and rva == stop_at:
                self.stopped_for = "hit %06x" % rva
                u.emu_stop()
            if self.trace_n and self.ninstr <= self.trace_n:
                self.logline("TRACE %06x %s" % (addr, self.rd(addr, 6).hex()))
            if not (0 <= rva < self.size) and not (STUB <= addr < STUB + STUB_SIZE):
                self.logline("EIP outside image: %08x" % addr)
                self.stopped_for = "eip %08x" % addr
                u.emu_stop()

        uc.hook_add(UC_HOOK_CODE, on_code)
        try:
            uc.emu_start(start, 0, count=max_instr)
        except UcError as exc:
            eip = uc.reg_read(UC_X86_REG_EIP)
            esp = uc.reg_read(UC_X86_REG_ESP)
            self.logline("UC ERROR %s at eip=%08x rva=%06x esp=%08x instr=%d"
                         % (exc, eip, eip - self.base, esp, self.ninstr))
            self.stopped_for = "uc error"
        self.logline("stop: %s instr=%d last_rva=%06x" %
                     (self.stopped_for or "count", self.ninstr, state["last"]))

    def dump(self, out: Path) -> None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(self.rd(self.base, self.size))
        print("wrote", out)


def main(argv: list[str]) -> int:
    mode = argv[0] if argv else "run"
    maxi = 400_000_000
    if "--max" in argv:
        maxi = int(argv[argv.index("--max") + 1], 0)
    state_path = HERE.parent / "out" / "085_ef" / "stage2_state.json"
    regs = [("eax", UC_X86_REG_EAX), ("ebx", UC_X86_REG_EBX), ("ecx", UC_X86_REG_ECX),
            ("edx", UC_X86_REG_EDX), ("esi", UC_X86_REG_ESI), ("edi", UC_X86_REG_EDI),
            ("ebp", UC_X86_REG_EBP), ("esp", UC_X86_REG_ESP), ("eflags", UC_X86_REG_EFLAGS)]
    if mode == "snapshot":
        emu = Emu()
        entry = BASE + emu.pe.OPTIONAL_HEADER.AddressOfEntryPoint
        emu.run(entry, maxi, stop_at=STAGE2)
        snap = {n: emu.uc.reg_read(r) for n, r in regs}
        emu.dump(IMG_OUT)
        import json
        state_path.write_text(json.dumps({"regs": snap, "instr": emu.ninstr}))
        print("stopped:", emu.stopped_for, "instr:", emu.ninstr)
        print("regs:", {k: hex(v) for k, v in snap.items()})
        return 0
    if mode == "resume":
        import json
        img = IMG_OUT.read_bytes()
        emu = Emu(image=img)
        st = json.loads(state_path.read_text())
        for n, r in regs:
            emu.uc.reg_write(r, st["regs"][n])
        emu.run(BASE + STAGE2, maxi)
        for line in emu.log:
            print(line)
        emu.dump(IMG_OUT)
        print("apis:", sorted(emu.seen_api))
        return 0
    if mode == "run":
        emu = Emu()
        entry = BASE + emu.pe.OPTIONAL_HEADER.AddressOfEntryPoint
        emu.run(entry, maxi)
        for line in emu.log:
            print(line)
        emu.dump(IMG_OUT)
        print("apis:", sorted(emu.seen_api))
        return 0
    if mode == "replay":
        img = Path(argv[1]).read_bytes()
        emu = Emu(image=img)
        emu.run(BASE + STAGE2, maxi)
        for line in emu.log:
            print(line)
        emu.dump(IMG_OUT)
        print("apis:", sorted(emu.seen_api))
        return 0
    print(__doc__)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
