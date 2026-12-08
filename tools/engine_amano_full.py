#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Package 085-Ef, round 4: run the un-LZMA'd image with a full 16 MB mapping.

What round 3 got wrong / did not know
-------------------------------------
* The entry stub at rva 0x14b2c0 memmoves the LZMA blob from 0x401006 up to
  0x4E4C59 and then LzmaDecode()s it to **0x401000, length 0x14A000** -- that is
  `.Amano\\x001` only.  Sections 2/3 of the image are the packer's own stub and
  data, kept verbatim; they are *not* part of the compressed payload.
* `.Amano\\x002` at rva 0x14b000 holds the 13-entry import table of the shell
  (`effd_sc.dll!GetModuleHandleA`/`GetProcAddress`, USER32!GetDC, DDRAW!
  DirectDrawCreateEx, ...).  In a real process the Windows loader has already
  resolved those slots when the stub runs, and stage-2 at rva 0x99da5 turns the
  two `jmp dword ptr [0xB1237]` placeholders into `jmp [0x54B104]` /
  `jmp [0x54B108]` (that is the whole prologue: `call $+5; pop eax; add eax,
  0xe6; add [eax+6],eax; add [eax+0xc],eax`) and then **calls** through them.
  So an emulator that re-installs its stubs only at process start dies on the
  very first `call 0x99ed1`, which round 3 reported as "an absolute operand
  ~6 MB above the image base".  The cure is to (re)bind the IAT after the
  decompression, exactly like the loader does.
* Therefore the real process does *not* need a 6 MB image; but mapping 16 MB
  costs nothing and proves the "out-of-image thunk" theory wrong for good.

This tool

    python tools/engine_amano_full.py stage1          # fresh, stop at rva 0x99da5
    python tools/engine_amano_full.py stage2 [--max N]
    python tools/engine_amano_full.py scan <bin>

`stage1` runs the LZMA stub from the entry point (134,394,691 instructions,
~90 s), stops right at 0x99da5 and saves the image + register file.  `stage2`
resumes there with a 16 MB mapping, rebinds the shell IAT, and logs:

    0x1b28b  RC4 KSA            ecx=state, [ebp+8]=keyptr, [ebp+0xc]=keylen
    0x1aed2  RC4 string decrypt esi=buf, [esp+4]=key, [esp+8]=len
    0x1a32f  Blowfish key sched [ebp+8]=bf ctx, [ebp+0xc]=Array<byte> key
    0x1a4b8  Blowfish decrypt   [ebp+8]=Array<byte> buf, [ebp+0xc]=key
    0x3ce73  the PAZ TOC site   (call 0x1a4b8 in the TOC path)

`Array<byte>` is [+0]=vtable, [+4]=length, [+8]=heap pointer, which is how the
exe's own `Array<byte>::set` (0x19ff9) fills the key objects the round-3 report
found at 0x13d32/0x13d4b.
"""
from __future__ import annotations

import collections
import json
import struct
import sys
import zlib
from pathlib import Path

from unicorn import (UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_UNMAPPED,
                     UC_HOOK_MEM_WRITE, UcError)
from unicorn.x86_const import (UC_X86_REG_EAX, UC_X86_REG_EBP, UC_X86_REG_EBX,
                               UC_X86_REG_ECX, UC_X86_REG_EDI, UC_X86_REG_EDX,
                               UC_X86_REG_EFLAGS, UC_X86_REG_EIP, UC_X86_REG_ESI,
                               UC_X86_REG_ESP)

from engine_amano_hook import BASE, Emu, STAGE2, STUB, STUB_SIZE
import engine_amano_hook as H

# The round-3 table only covers what the *packer* needed.  The game's CRT and
# engine need a few hundred more, and a missing entry is fatal: the stdcall
# callee fails to pop its arguments, so `ret` lands on the first argument and
# eip walks into data.  Values are argument bytes, as in engine_amano_hook.
EXTRA_ARGC: dict[str, int] = {
    "InitializeCriticalSection": 4, "DeleteCriticalSection": 4,
    "EnterCriticalSection": 4, "LeaveCriticalSection": 4,
    "TryEnterCriticalSection": 4, "InitializeCriticalSectionAndSpinCount": 8,
    "SetCriticalSectionSpinCount": 8, "GetCurrentThread": 0,
    "GetEnvironmentStrings": 0, "GetEnvironmentStringsW": 0,
    "FreeEnvironmentStringsA": 4, "FreeEnvironmentStringsW": 4,
    "GetSystemTimeAsFileTime": 4, "RtlUnwind": 16, "GetOEMCP": 0,
    "GetModuleHandleW": 4, "LoadLibraryW": 4, "CreateFileW": 28,
    "FindFirstFileW": 8, "FindNextFileW": 8, "GetFileAttributesW": 4,
    "SetFileAttributesW": 8, "GetModuleFileNameW": 12,
    "GetFullPathNameW": 16, "GetShortPathNameW": 12, "DeleteFileW": 4,
    "MoveFileW": 8, "CreateDirectoryW": 8, "RemoveDirectoryW": 4,
    "SetCurrentDirectoryW": 4, "GetCurrentDirectoryW": 8,
    "GetCommandLineW": 0, "lstrlenW": 4, "lstrcpyW": 8, "lstrcpynW": 12,
    "lstrcatW": 8, "lstrcmpW": 8, "lstrcmpiW": 8,
    "GetPrivateProfileStringW": 24, "WritePrivateProfileStringW": 16,
    "GetPrivateProfileIntW": 16,
    "CreateThread": 24, "ExitThread": 4, "GetExitCodeThread": 8,
    "SetThreadPriority": 8, "GetThreadPriority": 4, "SuspendThread": 4,
    "ResumeThread": 4, "TerminateThread": 8, "GetCurrentThreadId": 0,
    "GetCurrentProcessId": 0, "OpenProcess": 12, "DuplicateHandle": 28,
    "CreateMutexA": 12, "ReleaseMutex": 4, "OpenMutexA": 12,
    "CreateSemaphoreA": 16, "ReleaseSemaphore": 12,
    "WaitForMultipleObjects": 16, "CreateEventW": 16, "OpenEventA": 12,
    "SetEvent": 4, "ResetEvent": 4, "PulseEvent": 4,
    "GetOverlappedResult": 16, "CancelIo": 4,
    "VirtualQueryEx": 16, "VirtualAllocEx": 20, "VirtualFreeEx": 16,
    "FlushInstructionCache": 12, "GetSystemInfo": 4, "GetSystemTimes": 12,
    "GlobalMemoryStatus": 4, "GlobalHandle": 4, "GlobalUnlock": 4,
    "GlobalReAlloc": 12, "GlobalFlags": 4,
    "LocalReAlloc": 12, "LocalSize": 4, "LocalHandle": 4,
    "GetVersionExW": 4, "VerifyVersionInfoA": 16,
    "CompareStringA": 24, "CompareStringW": 24, "LCMapStringA": 24,
    "IsDBCSLeadByte": 4, "IsDBCSLeadByteEx": 8,
    "GetStringTypeA": 20, "GetStringTypeW": 20,
    "CharNextA": 4, "CharPrevA": 8, "CharNextW": 4, "CharPrevW": 8,
    "IsBadStringPtrA": 8, "IsBadStringPtrW": 8,
    "LoadLibraryExW": 12, "GetModuleHandleExW": 12, "FreeLibraryAndExitThread": 8,
    "GetProcAddress2": 8, "DisableThreadLibraryCalls": 4,
    "GetSystemDirectoryW": 8, "GetWindowsDirectoryW": 8, "GetTempPathA": 8,
    "GetTempFileNameA": 16, "SearchPathA": 24,
    "GetVolumeInformationW": 32, "GetDiskFreeSpaceA": 20,
    "SetErrorMode": 4, "GetLastError2": 0, "SetLastError2": 4,
    "FormatMessageA": 28, "FormatMessageW": 28,
    "OutputDebugStringW": 4, "IsDebuggerPresent": 0,
    "DebugBreak": 0, "FatalAppExitA": 8,
    "LoadStringA": 20, "LoadStringW": 20, "LoadIconW": 8, "LoadCursorW": 8,
    "LoadMenuW": 8, "LoadAcceleratorsW": 8, "FindResourceW": 12,
    "LoadResource": 8, "LockResource": 4, "SizeofResource": 8,
    "FreeResource": 4, "EnumResourceNamesW": 16, "UpdateResourceW": 24,
    "GetStartupInfoW": 4,
    "CreateWindowExW": 48, "RegisterClassW": 4, "RegisterClassExW": 4,
    "DestroyWindow": 4, "ShowWindow": 8, "UpdateWindow": 4,
    "SetWindowLongW": 12, "GetWindowLongW": 8, "SetWindowPos": 28,
    "GetClientRect": 8, "GetWindowRect": 8, "ScreenToClient": 8,
    "ClientToScreen": 8, "SetFocus": 4, "GetFocus": 0,
    "SetForegroundWindow": 4, "GetForegroundWindow": 0,
    "EnableWindow": 8, "IsWindowVisible": 4, "IsWindow": 4,
    "InvalidateRect": 12, "ValidateRect": 8, "BeginPaint": 8, "EndPaint": 8,
    "GetMessageW": 16, "PeekMessageW": 20, "DispatchMessageW": 4,
    "TranslateMessage": 4, "PostQuitMessage": 4, "DefWindowProcW": 16,
    "PostMessageW": 16, "SendMessageW": 16, "SendMessageA": 16,
    "RegisterWindowMessageA": 4, "GetSystemMenu": 8, "AppendMenuA": 20,
    "TrackPopupMenu": 28, "SetCapture": 4, "ReleaseCapture": 0,
    "SetCursorPos": 8, "GetCursorPos": 4, "ShowCursor": 4, "ClipCursor": 4,
    "LoadImageA": 24, "LoadImageW": 24, "CopyImage": 20,
    "GetKeyState": 4, "GetAsyncKeyState": 4, "GetKeyboardState": 4,
    "MapVirtualKeyA": 8, "VkKeyScanA": 4, "ToUnicode": 20,
    "SetTimer": 16, "KillTimer": 8, "GetDoubleClickTime": 0,
    "MessageBeep": 4, "SetRect": 20, "GetSystemMetrics": 4,
    "SystemParametersInfoA": 16, "GetDesktopWindow": 0,
    "MonitorFromWindow": 8, "GetMonitorInfoA": 8,
    "ChangeDisplaySettingsExA": 24, "EnumDisplayDevicesA": 16,
    "GetDCEx": 12, "GetWindowDC": 4, "DrawTextA": 24,
    "SetBkMode": 8, "SetTextColor": 8, "SetBkColor": 8,
    "CreateSolidBrush": 4, "CreatePen": 12, "CreateRectRgn": 16,
    "FillRect": 12, "FrameRect": 12, "PatBlt": 24,
    "GetObjectA": 12, "GetObjectW": 12, "GetStockObject": 4,
    "CreateCompatibleBitmap": 12, "GetPixel": 12, "SetPixel": 16,
    "SetStretchBltMode": 8, "StretchDIBits": 52, "SetDIBColorTable": 16,
    "GetDIBColorTable": 16, "CreatePalette": 4, "RealizePalette": 4,
    "SelectPalette": 12, "AnimatePalette": 16,
    "TextOutW": 20, "ExtTextOutA": 32, "ExtTextOutW": 32,
    "GetTextExtentPoint32W": 16, "GetCharABCWidthsW": 16,
    "GetTextFaceW": 12, "EnumFontFamiliesExW": 24,
    "CreateFontA": 56, "CreateFontW": 56, "AddFontResourceExA": 12,
    "RemoveFontResourceExW": 12, "GetGlyphOutlineA": 28,
    "CreateDCA": 8, "CreateDCW": 8, "ResetDCA": 8, "GetDeviceCaps2": 8,
    "StartDocA": 8, "EndDoc": 4, "StartPage": 4, "EndPage": 4,
    "DirectDrawCreate": 12, "DirectDrawCreateClipper": 12,
    "DirectSoundCreate": 12, "DirectSoundEnumerateA": 8,
    "DirectInput8Create": 20, "DirectDrawEnumerateA": 8,
    "CoCreateInstance": 20, "CoGetClassObject": 20, "CoTaskMemFree": 4,
    "CoTaskMemAlloc": 4, "OleInitialize": 4, "OleUninitialize": 0,
    "SysAllocString": 4, "SysFreeString": 4, "VariantInit": 4,
    "SHGetPathFromIDListA": 8, "SHGetSpecialFolderPathA": 16,
    "SHGetFileInfoA": 20, "ShellExecuteA": 24, "ShellExecuteW": 24,
    "ImmGetContext2": 4, "ImmGetCompositionStringA": 16,
    "ImmSetCompositionStringA": 24, "ImmNotifyIME": 16,
    "ImmAssociateContext": 8, "ImmGetDefaultIMEWnd": 4,
    "ImmGetCandidateListA": 16, "ImmSetCandidateWindow": 8,
    "ImmGetConversionStatus": 8, "ImmSetConversionStatus": 8,
    "GetSystemDefaultLCID": 0, "GetUserDefaultLCID": 0,
    "GetLocaleInfoA": 16, "GetTimeFormatA": 24, "GetDateFormatA": 24,
    "GetLocalTime2": 4, "SystemTimeToFileTime": 8, "FileTimeToLocalFileTime": 8,
    "FileTimeToSystemTime": 8, "GetFileTime": 16, "SetFileTime": 16,
    "GetFileSizeEx": 8, "SetFilePointerEx": 20, "LockFile": 20, "UnlockFile": 20,
    "CreateFileMappingA": 24, "MapViewOfFile": 20, "UnmapViewOfFile": 4,
    "CreateFileMappingW": 24, "MapViewOfFileEx": 24,
    "GetProcessAffinityMask": 12, "SetThreadAffinityMask": 8,
    "QueryPerformanceCounter2": 4, "GetSystemTimeAdjustment": 12,
    "RtlMoveMemory": 12, "RtlZeroMemory": 8, "RtlFillMemory": 12,
    "RtlCompareMemory": 12, "RtlCopyMemory": 12,
    "GetComputerNameA": 8, "GetUserNameA": 8,
    "RegEnumKeyExA": 32, "RegEnumValueA": 32, "RegSetValueExW": 24,
    "RegQueryInfoKeyA": 48, "RegCreateKeyA": 12, "RegOpenKeyA": 12,
    "RegDeleteValueA": 8, "RegFlushKey": 4,
    "GetShortPathNameW": 12, "GetLongPathNameA": 12,
    "SetConsoleCtrlHandler": 8, "GetConsoleMode": 8, "SetConsoleMode": 8,
    "AllocConsole": 0, "FreeConsole": 0, "GetConsoleWindow": 0,
    "WriteConsoleA": 20, "ReadConsoleA": 20,
    "Beep": 8, "GetDriveTypeW": 4, "GetLogicalDrives": 0,
    "CreateDirectoryExA": 12, "SetFileSecurityA": 12,
    "GetCurrentHwProfileA": 4, "GetKeyboardLayout": 4,
    "GetKeyboardLayoutList": 8, "ActivateKeyboardLayout": 8,
    # --- second sweep: every name the game's own IAT resolver asked for ---
    "BringWindowToTop": 4, "CoFreeUnusedLibraries": 0, "CreatePopupMenu": 0,
    "DestroyMenu": 4, "DialogBoxParamA": 20, "EndDialog": 8,
    "EnumFontFamiliesExA": 24, "EnumWindows": 8, "FindWindowA": 8,
    "FindWindowExA": 16, "GetCapture": 0, "GetDlgItem": 8,
    "GetDlgItemTextA": 16, "GetFileVersionInfoA": 16,
    "GetFileVersionInfoSizeA": 8, "GetLastActivePopup": 4, "GetParent": 4,
    "GetTextMetricsA": 8, "GetWindowLongA": 8, "GetWindowPlacement": 8,
    "GetWindowThreadProcessId": 8, "HeapCompact": 8, "ImmSetOpenStatus": 8,
    "InterlockedDecrement": 4, "InterlockedExchange": 8, "InterlockedIncrement": 4,
    "IsIconic": 4, "IsZoomed": 4, "LCMapStringW": 24, "LoadAcceleratorsA": 8,
    "ReadProcessMemory": 20, "RegisterClassExA": 4,
    "SHGetSpecialFolderLocation": 12, "SetDlgItemTextA": 12, "SetParent": 8,
    "SetStdHandle": 8, "SetWindowLongA": 12, "SetWindowPlacement": 8,
    "SetWindowTextA": 8, "Shell_NotifyIconA": 8, "TranslateAcceleratorA": 12,
    "WINNLSEnableIME": 8, "WriteProcessMemory": 20, "joyGetNumDevs": 0,
    "timeBeginPeriod": 4, "timeEndPeriod": 4, "timeGetDevCaps": 8,
    "timeKillEvent": 4,
}
H.ARGC.update(EXTRA_ARGC)

PAGE = 0x1000
MAP = 0x1000000
OUTDIR = Path(__file__).resolve().parent.parent / "out" / "085_ef"
PRE_IMG = OUTDIR / "image_pre_stage2.bin"
PRE_REG = OUTDIR / "pre_stage2_regs.json"
DONE_IMG = OUTDIR / "image_stage2_done.bin"
FULL_OUT = OUTDIR / "image_stage2_full.bin"

RC4_KSA, RC4_PRGA, RC4_STR = 0x1B28B, 0x1B327, 0x1AED2
BF_INIT, BF_BUF = 0x1A32F, 0x1A4B8
PAZ_TOC = 0x3CE73
IAT_LO, IAT_HI = 0x14B104, 0x14B170    # 13 slots, see the packed exe's import table

def rc4(key: bytes, data: bytes) -> bytes:
    S = list(range(256))
    j = 0
    kb = max(len(key), 1)
    for i in range(256):
        j = (j + S[i] + key[i % kb]) & 0xFF
        S[i], S[j] = S[j], S[i]
    i = j = 0
    out = bytearray()
    for ch in data:
        i = (i + 1) & 0xFF
        j = (j + S[i]) & 0xFF
        S[i], S[j] = S[j], S[i]
        out.append(ch ^ S[(S[i] + S[j]) & 0xFF])
    return bytes(out)


REG8 = {"eax": UC_X86_REG_EAX, "ebx": UC_X86_REG_EBX, "ecx": UC_X86_REG_ECX,
        "edx": UC_X86_REG_EDX, "esi": UC_X86_REG_ESI, "edi": UC_X86_REG_EDI,
        "ebp": UC_X86_REG_EBP, "esp": UC_X86_REG_ESP, "eflags": UC_X86_REG_EFLAGS}


class BigEmu(Emu):
    """Round-3 emulator + 16 MB mapping + crypto watches + IAT rebinding."""

    def __init__(self, image: bytes | None = None, map_size: int = MAP):
        super().__init__(image=image)
        extra = ((map_size - self.size) + PAGE - 1) & ~(PAGE - 1)
        if extra > 0:
            self.uc.mem_map(self.base + self.size, extra)
        self.map_size = self.size + max(extra, 0)
        self.ev: list[str] = []
        self.extra_reads: dict[int, int] = {}
        self.extra_write_pages: set[int] = set()
        self.extra_writes = 0
        self.pages: list[int] = []
        self.crypto: list[dict] = []
        self.apilog: dict[str, int] = {}
        self.opens: list[str] = []
        self.unmapped: list[str] = []
        self.run_stop = ""
        self.ring: collections.deque[str] = collections.deque(maxlen=120)
        self.apiring: collections.deque[str] = collections.deque(maxlen=60)
        self.bound = False
        import os
        self.trace = int(os.environ.get("EF_TRACE", "0"))
        # The Chinese build still runs minori's HKLM SerialCode / InstallKeyCode
        # checks (rva 0x13a69, 0x13a93, 0x13b06, 0x13b18).  Only the data path
        # matters here, so every failure branch is forced onto its success path.
        self.patches: dict[int, int] = {0x13A69: 0x13A6D, 0x13A93: 0x13A98,
                                        0x13B06: 0x13B11, 0x13B18: 0x13B35}
        self.patched: set[int] = set()
        self.tls: dict[int, int] = {}
        self.modmap: dict[int, str] = {}
        self.procmap: dict[tuple[int, str], str] = {}
        self.install_teb()
        self.install_big_hooks()

    # ---------------------------------------------------------------- helpers
    def logev(self, s: str, cap: int = 200000) -> None:
        if len(self.ev) < cap:
            self.ev.append(s)

    def arr(self, obj: int) -> tuple[int, int, int]:
        if not obj:
            return 0, 0, 0
        return self.u32(obj + 4), self.u32(obj + 8), self.u32(obj)

    def arr_bytes(self, obj: int, cap: int = 96) -> bytes:
        n, ptr, _ = self.arr(obj)
        return self.rd(ptr, min(n, cap))

    def rebind_iats(self) -> None:
        """Do what the Windows loader did before the entry stub ran."""
        for mod in self.pe.DIRECTORY_ENTRY_IMPORT:
            ft = mod.struct.FirstThunk
            for i, imp in enumerate(mod.imports):
                nm = (imp.name or b"ord%d" % imp.ordinal).decode("latin1")
                self.wr32(self.base + ft + i * 4, self.stub_for(nm))
        self.bound = True

    # ---------------------------------------------------------------- hooks
    def install_teb(self) -> None:
        """Minimal TEB + PEB so `mov eax, fs:[0]` / CRT init work.

        The game's CRT startup at rva 0x832a9 is `mov eax, fs:[0]; push eax;
        mov fs:[0], esp` -- without an FS base unicorn faults on address 0.
        """
        uc = self.uc
        # unicorn 2.x ignores FS_BASE in 32-bit mode, and fs:[0] then reads
        # linear 0 -- so put the fake TEB/PEB at linear 0/0x1000 instead.
        teb, peb = 0x0, 0x1000
        for a in (teb, peb):
            uc.mem_map(a, 0x1000)
            uc.mem_write(a, b"\0" * 0x1000)
        self.wr32(teb + 0x00, 0xFFFFFFFF)      # SEH chain end
        self.wr32(teb + 0x04, 0x13FFFF00)      # stack base
        self.wr32(teb + 0x08, 0x10000000)      # stack limit
        self.wr32(teb + 0x18, teb)             # self
        self.wr32(teb + 0x1C, 0x00002700)      # client id: process
        self.wr32(teb + 0x20, 0x00002701)      # client id: thread
        self.wr32(teb + 0x24, 0x00002701)      # thread id
        self.wr32(teb + 0x30, peb)             # PEB
        self.wr32(teb + 0x50, peb + 0x20)      # PEBActivationContext-ish
        self.wr32(peb + 0x00, 0)               # InheritedAddressSpace ...
        self.wr32(peb + 0x08, 0x400000)        # ImageBaseAddress
        self.wr32(peb + 0x18, 0x30000000)      # ProcessHeap
        self.wr32(peb + 0x68, 0)               # NtGlobalFlag
        self.teb, self.peb = teb, peb
        print("TEB %08x PEB %08x (linear 0)" % (teb, peb))

    def install_big_hooks(self) -> None:
        uc = self.uc
        for addr, fn in ((BF_INIT, self.on_bf_init), (BF_BUF, self.on_bf_buf),
                         (RC4_STR, self.on_rc4_str), (PAZ_TOC, self.on_paz_toc)):
            uc.hook_add(UC_HOOK_CODE, fn, begin=self.base + addr, end=self.base + addr)
        lo = self.base + self.size
        hi = self.base + self.map_size - 1
        uc.hook_add(UC_HOOK_MEM_READ, self.on_extra_read, begin=lo, end=hi)
        uc.hook_add(UC_HOOK_MEM_WRITE, self.on_extra_write, begin=lo, end=hi)
        uc.hook_add(UC_HOOK_MEM_UNMAPPED, self.on_unmapped)

    def on_bf_init(self, uc, addr, size, _ud) -> None:
        ebp = uc.reg_read(UC_X86_REG_EBP)
        bf, kobj = self.u32(ebp + 8), self.u32(ebp + 0xC)
        n, ptr, vt = self.arr(kobj)
        kb = self.arr_bytes(kobj)
        rec = {"fn": "BF_INIT", "bf": bf, "keyobj": kobj, "keylen": n,
               "keyptr": ptr, "key": kb.hex(),
               "eip": uc.reg_read(UC_X86_REG_EIP) - self.base}
        self.crypto.append(rec)
        self.logev("BF_INIT keyobj=%08x vt=%08x len=%d ptr=%08x key=%s" %
                   (kobj, vt, n, ptr, kb.hex()))

    def on_bf_buf(self, uc, addr, size, _ud) -> None:
        ebp = uc.reg_read(UC_X86_REG_EBP)
        buf, kobj = self.u32(ebp + 8), self.u32(ebp + 0xC)
        bn, bptr, _ = self.arr(buf)
        kn, kptr, _ = self.arr(kobj)
        kb = self.arr_bytes(kobj)
        head = self.rd(bptr, min(bn, 24))
        rec = {"fn": "BF_BUF", "bufsize": bn, "bufptr": bptr, "keylen": kn,
               "key": kb.hex(), "in": head.hex(),
               "eip": uc.reg_read(UC_X86_REG_EIP) - self.base}
        self.crypto.append(rec)
        self.logev("BF_BUF size=%d ptr=%08x keylen=%d key=%s in=%s" %
                   (bn, bptr, kn, kb.hex(), head.hex()))

    def on_paz_toc(self, uc, addr, size, _ud) -> None:
        ebp = uc.reg_read(UC_X86_REG_EBP)
        self.logev("PAZ_TOC eip=%06x buf=%08x key=%08x" %
                   (addr - self.base, ebp - 0x50, self.u32(ebp - 0x54)))

    def on_rc4_str(self, uc, addr, size, _ud) -> None:
        """rva 0x1aed2(buf, keyptr, keylen) -- in-place RC4 of a NUL-terminated
        string.  Round 3 read the arguments off the wrong stack slots, so log
        the real ones and decrypt a copy here."""
        esp = uc.reg_read(UC_X86_REG_ESP)
        sptr, kptr, klen = self.u32(esp + 4), self.u32(esp + 8), self.u32(esp + 0xC)
        if not klen:
            klen = len(self.cstr(kptr, 64))
        key = self.rd(kptr, min(klen, 64))
        raw = self.rd(sptr, 96).split(b"\0")[0]
        self.logev("RC4_STR buf=%08x len=%d key=%r raw=%r plain=%r" %
                   (sptr, len(raw), key, raw, rc4(key, raw)))

    def on_extra_read(self, uc, access, address, size, value, _ud) -> None:
        if address not in self.extra_reads:
            self.extra_reads[address] = uc.reg_read(UC_X86_REG_EIP) - self.base
            if len(self.extra_reads) <= 200:
                self.logev("R %08x size=%d rva=%06x outside image" %
                           (address, size, self.extra_reads[address]))

    def on_extra_write(self, uc, access, address, size, value, _ud) -> None:
        self.extra_writes += 1
        page = address & ~0xFFF
        if page not in self.extra_write_pages:
            self.extra_write_pages.add(page)
            if len(self.extra_write_pages) <= 200:
                self.logev("W %08x size=%d rva=%06x page=%06x outside image" %
                           (address, size, uc.reg_read(UC_X86_REG_EIP) - self.base,
                            page - self.base))

    def on_unmapped(self, uc, access, address, size, value, _ud) -> None:
        eip = uc.reg_read(UC_X86_REG_EIP)
        txt = "UNMAPPED a=%d addr=%08x size=%d eip=%08x rva=%06x" % (
            access, address, size, eip, eip - self.base)
        self.unmapped.append(txt)
        self.logev(txt)
        return False

    SERIALS = ("31t2Edk4", "G4YS36o7", "umTkCwX7", "97Hy2gfd")

    def serial_for(self, value_name: str) -> bytes | None:
        low = value_name.lower()
        if "serial" in low or "installkey" in low or "keycode" in low:
            return self.SERIALS[0].encode()
        return None

    # --------------------------------------------------------------- api hook
    def api(self, name: str, a: list[int]) -> int:
        self.apilog[name] = self.apilog.get(name, 0) + 1
        self.apiring.append("%s(%s)" % (name, ", ".join("%x" % x for x in a)))
        if self.apilog[name] == 1:
            self.logev("API1 %s(%s)" % (name, ", ".join("%x" % x for x in a)))
        if name in ("CreateFileA", "CreateFileW"):
            self.opens.append(self.cstr(a[0]).decode("latin1", "replace"))
        if name in ("GetModuleHandleA", "GetModuleHandleW"):
            # The stock stub returns the *image base* for anything that is not
            # "*.dll", which makes GetModuleHandleA("KERNEL32") == the exe and
            # the following `call eax` jump into "MZ".  Give every module a
            # distinct fake handle instead.
            p = a[0]
            if not p:
                return self.base
            s = self.cstr(p).lower()
            if s in (b"ef_fd_cn.exe", b"effd_cn.exe", b"ef_fd.exe"):
                return self.base
            h = 0x10000000 + (zlib.crc32(s) & 0xFFFF)
            self.modmap[h] = s.decode("latin1")
            return h
        if name == "GetProcAddress":
            h, p = a[0], a[1]
            if not p:
                return 0
            nm = self.cstr(p).decode("latin1")
            if h == self.base:
                # the exe exports nothing
                return 0
            self.procmap[(h, nm)] = self.modmap.get(h, "?")
            return self.stub_for(nm)
        if name in ("LoadLibraryA", "LoadLibraryW", "LoadLibraryExA"):
            s = self.cstr(a[0]).lower()
            h = 0x10000000 + (zlib.crc32(s) & 0xFFFF)
            self.modmap[h] = s.decode("latin1")
            return h
        if name == "GetTimeZoneInformation":
            # rva 0x139cf compares TIME_ZONE_INFORMATION.Bias with 0xFFFFFDE4
            # (-540 = JST, UTC+9); anything else makes the game pop its
            # "「天使的星期日」" error box and quit before touching a .paz.
            buf = a[0]
            self.wr(buf, struct.pack("<i", -540) + b"\0" * 168)
            return 1
        if name in ("RegOpenKeyExA", "RegOpenKeyExW"):
            key = self.cstr(a[1]).decode("latin1", "replace")
            self.logev("REG open %r" % key)
            if a[4]:
                self.wr32(a[4], 0x40000001)
            return 0
        if name in ("RegQueryValueExA", "RegQueryValueExW"):
            vn = self.cstr(a[1]).decode("latin1", "replace")
            data, size = a[4], a[5]
            val = self.serial_for(vn)
            self.logev("REG query %r -> %r" % (vn, val))
            if val is None:
                return 2
            if data:
                self.wr(data, val + b"\0")
            if size:
                self.wr32(size, len(val) + 1)
            return 0
        if name == "InterlockedIncrement":
            v = (self.u32(a[0]) + 1) & 0xFFFFFFFF
            self.wr32(a[0], v)
            return v
        if name == "InterlockedDecrement":
            v = (self.u32(a[0]) - 1) & 0xFFFFFFFF
            self.wr32(a[0], v)
            return v
        if name == "InterlockedExchange":
            old = self.u32(a[0])
            self.wr32(a[0], a[1])
            return old
        if name in ("SetStdHandle", "timeBeginPeriod", "timeEndPeriod",
                    "CoFreeUnusedLibraries", "ImmSetOpenStatus",
                    "WINNLSEnableIME", "SetWindowPlacement"):
            return 0
        if name in ("GetParent", "GetCapture", "GetDlgItem", "GetLastActivePopup",
                    "SHGetSpecialFolderLocation", "GetFileVersionInfoA",
                    "GetFileVersionInfoSizeA", "ReadProcessMemory",
                    "WriteProcessMemory", "EnumWindows", "EnumFontFamiliesExA"):
            return 0
        if name == "CreatePopupMenu":
            return 0x50010000
        if name == "TlsAlloc":
            idx = len(self.tls)
            self.tls[idx] = 0
            return idx
        if name == "TlsFree":
            return 1
        if name == "TlsSetValue":
            self.tls[a[0]] = a[1]
            return 1
        if name == "TlsGetValue":
            return self.tls.get(a[0], 0)
        if name in ("InitializeCriticalSection", "InitializeCriticalSectionAndSpinCount"):
            return 1
        if name in ("MessageBoxA", "MessageBoxW"):
            txt = self.rd(a[1], 512).split(b"\0")[0]
            cap = self.rd(a[2], 256).split(b"\0")[0]
            for enc in ("gbk", "cp932", "latin1"):
                try:
                    self.logev("MSGBOX [%s] %r / %r" % (enc, txt.decode(enc), cap.decode(enc)))
                    break
                except UnicodeDecodeError:
                    continue
            return 1
        return super().api(name, a)

    # -------------------------------------------------------------------- run
    def go(self, start: int, max_instr: int = 300_000_000) -> None:
        uc = self.uc
        last = {"rva": 0}
        pages: set[int] = set()

        def on_code(u, addr, size, _ud):
            self.ninstr += 1
            rva = addr - self.base
            last["rva"] = rva
            if self.trace and self.ninstr <= self.trace:
                regs = " ".join("%s=%x" % (n, u.reg_read(r))
                                for n, r in (("eax", UC_X86_REG_EAX),
                                             ("ebx", UC_X86_REG_EBX),
                                             ("ecx", UC_X86_REG_ECX),
                                             ("edx", UC_X86_REG_EDX),
                                             ("esi", UC_X86_REG_ESI),
                                             ("edi", UC_X86_REG_EDI),
                                             ("ebp", UC_X86_REG_EBP),
                                             ("esp", UC_X86_REG_ESP)))
                self.logev("T %06x %s %s" % (rva, self.rd(addr, 8).hex(), regs), cap=300000)
            self.ring.append("T %06x %s eax=%x ebx=%x ecx=%x edx=%x esi=%x edi=%x ebp=%x esp=%x" % (
                rva, self.rd(addr, 8).hex(),
                u.reg_read(UC_X86_REG_EAX), u.reg_read(UC_X86_REG_EBX),
                u.reg_read(UC_X86_REG_ECX), u.reg_read(UC_X86_REG_EDX),
                u.reg_read(UC_X86_REG_ESI), u.reg_read(UC_X86_REG_EDI),
                u.reg_read(UC_X86_REG_EBP), u.reg_read(UC_X86_REG_ESP)))
            if not (0 <= rva < self.map_size) and not (STUB <= addr < STUB + STUB_SIZE):
                self.run_stop = "eip %08x outside map" % addr
                self.logev("STOP " + self.run_stop)
                u.emu_stop()
                return
            if rva in self.patches and rva not in self.patched:
                self.patched.add(rva)
                tgt = self.base + self.patches[rva]
                self.logev("PATCH %06x -> %06x" % (rva, self.patches[rva]))
                u.reg_write(UC_X86_REG_EIP, tgt)
                return
            if not self.bound and rva == STAGE2:
                self.rebind_iats()
                self.logev("REBIND iat at instr=%d" % self.ninstr)
            page = addr & ~0xFFF
            if page not in pages:
                pages.add(page)
                if len(self.pages) < 300:
                    self.pages.append(page - self.base)
                    self.logev("PAGE %06x @instr=%d" % (page - self.base, self.ninstr))

        uc.hook_add(UC_HOOK_CODE, on_code)
        try:
            uc.emu_start(start, 0, count=max_instr)
            if not self.run_stop:
                self.run_stop = "instruction budget exhausted"
        except UcError as exc:
            eip = uc.reg_read(UC_X86_REG_EIP)
            self.run_stop = "uc error %s rva=%06x" % (exc, eip - self.base)
            self.logev("STOP " + self.run_stop)
        self.logev("END %s instr=%d last=%06x" % (self.run_stop, self.ninstr, last["rva"]))

    def call_fn(self, addr: int, sentinel: int = 0x5001FFF0, budget: int = 3_000_000) -> str:
        """Call one function and return to `sentinel` (inside the stub page)."""
        uc = self.uc
        esp = uc.reg_read(UC_X86_REG_ESP) - 4
        self.wr32(esp, sentinel)
        uc.reg_write(UC_X86_REG_ESP, esp)
        self.run_stop = ""
        try:
            uc.emu_start(addr, sentinel, count=budget)
        except UcError as exc:
            self.run_stop = "ctor %06x: %s" % (addr - self.base, exc)
        return self.run_stop

    def dump_full(self, out: Path) -> None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(self.rd(self.base, self.map_size))
        print("wrote", out, self.map_size)

    def report(self) -> None:
        for line in self.ev:
            print(line)
        print("--- last instructions ---")
        for line in self.ring:
            print(line)
        print("--- apis:", sorted(self.apilog.items()))
        print("--- opens:", self.opens[:40])
        print("--- crypto hits:", len(self.crypto))
        rev = {}
        for k, v in self.stub_names.items():
            rev[v] = k
        print("--- game IAT 0x9a000..0x9a100:")
        for i in range(0, 0x100, 4):
            v = self.u32(self.base + 0x9A000 + i)
            print("   %06x %08x %s" % (0x9A000 + i, v, rev.get(v, "")))
        names = sorted({n for (_h, n) in self.procmap})
        print("--- last api calls ---")
        for line in self.apiring:
            print("  A", line)
        print("--- resolved names (%d): %s" % (len(names), " ".join(names)))


def stage1(max_instr: int) -> int:
    emu = BigEmu(map_size=MAP)
    entry = emu.base + emu.pe.OPTIONAL_HEADER.AddressOfEntryPoint
    emu.bound = True          # do not touch the IAT during the LZMA run

    def stop_at_stage2(u, addr, size, _ud):
        if addr - emu.base == STAGE2:
            emu.run_stop = "stopped at stage2"
            u.emu_stop()

    from unicorn import UC_HOOK_CODE as HC
    emu.uc.hook_add(HC, stop_at_stage2, begin=emu.base + STAGE2, end=emu.base + STAGE2)
    emu.go(entry, max_instr)
    print(emu.ev[-3:])
    PRE_IMG.write_bytes(emu.rd(emu.base, emu.size))
    snap = {n: emu.uc.reg_read(r) for n, r in REG8.items()}
    PRE_REG.write_text(json.dumps({"regs": snap, "instr": emu.ninstr}))
    print("stop:", emu.run_stop, "instr:", emu.ninstr)
    print("regs:", {k: hex(v) for k, v in snap.items()})
    print("wrote", PRE_IMG, PRE_REG)
    return 0


def stage2(max_instr: int, map_size: int = MAP) -> int:
    img = PRE_IMG.read_bytes()
    emu = BigEmu(image=img, map_size=map_size)
    st = json.loads(PRE_REG.read_text())
    for name, reg in REG8.items():
        emu.uc.reg_write(reg, st["regs"][name])
    emu.ninstr = 0
    emu.bound = False        # rebind the shell IAT as soon as 0x99da5 is reached
    emu.go(emu.base + STAGE2, max_instr)
    emu.report()
    emu.dump_full(FULL_OUT)
    return 0


def full(max_instr: int, map_size: int = MAP) -> int:
    """stage 2 -> the real CRT `_start` -> the game, serial checks patched out."""
    img = PRE_IMG.read_bytes()
    emu = BigEmu(image=img, map_size=map_size)
    st = json.loads(PRE_REG.read_text())
    for name, reg in REG8.items():
        emu.uc.reg_write(reg, st["regs"][name])
    emu.ninstr = 0
    emu.bound = False
    emu.go(emu.base + STAGE2, max_instr)
    emu.report()
    emu.dump_full(FULL_OUT)
    return 0


def stage2only(max_instr: int, map_size: int = MAP) -> int:
    """Run stage 2 and stop the moment it jumps into the game entry (0x8329a)."""
    img = PRE_IMG.read_bytes()
    emu = BigEmu(image=img, map_size=map_size)
    st = json.loads(PRE_REG.read_text())
    for name, reg in REG8.items():
        emu.uc.reg_write(reg, st["regs"][name])
    emu.ninstr = 0
    emu.bound = False

    def stop_hook(u, addr, size, _ud):
        if addr - emu.base == 0x8329A:
            emu.run_stop = "reached game entry"
            u.emu_stop()

    from unicorn import UC_HOOK_CODE as HC
    emu.uc.hook_add(HC, stop_hook, begin=emu.base + 0x8329A, end=emu.base + 0x8329A)
    emu.go(emu.base + STAGE2, max_instr)
    print(emu.run_stop, emu.ninstr, emu.crypto[:3])
    DONE_IMG.write_bytes(emu.rd(emu.base, emu.size))
    print("wrote", DONE_IMG)
    return 0


def winmain(max_instr: int, map_size: int = MAP) -> int:
    """stage 2 -> every static initialiser -> WinMain(0x136f3).

    The packer stripped the CRT's .CRT tables, but the MSVC dynamic-init thunks
    survive (`call $+5; jmp` + `mov ecx, offset object; jmp ctor`).  They are
    listed by signature, called in order, and only then is WinMain entered with
    a synthetic frame -- without them the game's C++ globals have NULL vtables
    and it dies at rva 0x1f41d.
    """
    img = PRE_IMG.read_bytes()
    emu = BigEmu(image=img, map_size=map_size)
    st = json.loads(PRE_REG.read_text())
    for name, reg in REG8.items():
        emu.uc.reg_write(reg, st["regs"][name])
    emu.ninstr = 0
    emu.bound = False
    cmd = 0x60000100
    emu.write_str(cmd, b"ef_fd_cn.exe")

    def jump_hook(u, addr, size, _ud):
        if addr - emu.base != 0x8329A:
            return
        u.emu_stop()

    from unicorn import UC_HOOK_CODE as HC
    emu.uc.hook_add(HC, jump_hook, begin=emu.base + 0x8329A, end=emu.base + 0x8329A)
    emu.go(emu.base + STAGE2, max_instr)
    emu.logev("stage2 done: %s" % emu.run_stop)
    ctors = [int(x, 0) for x in (OUTDIR / "ctors.txt").read_text().split()]
    ok = fail = 0
    for c in ctors:
        if c < 0x10000:
            continue
        st2 = emu.call_fn(emu.base + c)
        if "ctor" in st2:
            fail += 1
            emu.logev("CTOR %06x FAIL %s" % (c, st2))
        else:
            ok += 1
    emu.logev("ctors ok=%d fail=%d" % (ok, fail))
    esp = 0x13FFF000
    for v in (0xDEADBEEF, 1, cmd, 0, emu.base):
        esp -= 4
        emu.wr32(esp, v)
    uc = emu.uc
    uc.reg_write(UC_X86_REG_ESP, esp)
    uc.reg_write(UC_X86_REG_EBP, esp)
    emu.logev("CALL WinMain esp=%08x" % esp)
    st3 = emu.call_fn(emu.base + 0x136F3, budget=max_instr)
    emu.logev("WinMain: %s" % st3)
    emu.report()
    emu.dump_full(FULL_OUT)
    return 0


def scan(path: Path) -> int:
    d = path.read_bytes()
    print("size", len(d), hex(len(d)))
    for off in range(0, len(d) - 0x40, 0x1000):
        if d[off:off + 2] == b"MZ":
            lf = struct.unpack_from("<I", d, off + 0x3C)[0]
            if 0 < lf < 0x400 and off + lf + 4 <= len(d) and d[off + lf:off + lf + 4] == b"PE\0\0":
                print("PE @ %06x" % off)
    return 0


def main(argv: list[str]) -> int:
    mode = argv[0] if argv else "stage2"
    max_instr = 300_000_000
    map_size = MAP
    if "--max" in argv:
        max_instr = int(argv[argv.index("--max") + 1], 0)
    if "--map" in argv:
        map_size = int(argv[argv.index("--map") + 1], 0)
    if mode == "stage1":
        return stage1(max_instr)
    if mode == "stage2":
        return stage2(max_instr, map_size)
    if mode == "full":
        return full(max_instr, map_size)
    if mode == "stage2only":
        return stage2only(max_instr, map_size)
    if mode == "winmain":
        return winmain(max_instr, map_size)
    if mode == "scan":
        return scan(Path(argv[1]))
    print(__doc__)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
