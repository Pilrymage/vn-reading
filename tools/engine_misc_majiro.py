#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Majiro engine: `MajiroArcV2.000` archive reader and `MajiroObjX` decoder.

Archive (little-endian), confirmed on Narcissu 3rd `scenario.arc`:

    0x00  'MajiroArcV2.000\\0'     (16 bytes)
    0x10  u32 file_count
    0x14  u32 name_offset          absolute; == 0x1C + 12 * file_count
    0x18  u32 data_offset          absolute; == name_offset + total name bytes
    0x1C  FileTable[file_count]    { u32 hash; u32 offset; u32 size }
          name area                NUL-terminated cp932 names, same order
          data area                from data_offset to EOF

`offset` is already absolute, so `blob[offset:offset+size]` is the file.  (A
first pass that added `data_offset` to every offset still produced a matching
`MajiroObj` magic at delta 0 only, which is how the absolute reading was
confirmed on all 122 entries.)

Script (`mjo`), per lolex.org "Lightpath" chapters 4-5:

    0x00  'MajiroObjX1.000\\0'     X = encrypted bytecode, V = plain
    0x10  u32 entry_point
    0x14  u32 skip_flag
    0x18  u32 offset_count
    0x1C  { u32 skip; u32 offset } * offset_count
          u32 bytecode_size        == file_size - 0x1C - offset_count*8 - 4
          bytecode

Strings inside the (decrypted) bytecode are `LL LL <cp932 bytes> 00`, where
LL LL counts the bytes including the terminating NUL.
"""
from __future__ import annotations

import re
import struct
from pathlib import Path


def _crc32_lut() -> bytes:
    poly = 0xEDB88320
    out = bytearray()
    for seed in range(256):
        v = seed
        for _ in range(8):
            v = (v >> 1) ^ poly if v & 1 else v >> 1
        out += struct.pack("<I", v)
    return bytes(out)


CRYPT32 = _crc32_lut()  # 1024-byte fixed key used by MajiroObjX

# opcode -> operand encoding, from AtomCrafty/MajiroTools Opcode.cs.
#   t type-list (u16 count + bytes)  s string (u16 size incl. NUL)  f flags u16
#   h u32 hash   o i16 var offset   0 u32 placeholder  i i32  r f32
#   a u16 arg count  j i32 jump  l u16 line  c u16 count + i32s
OPCODES: dict[int, str] = {
    0x800: "i", 0x801: "s", 0x802: "fho", 0x803: "r",
    0x80F: "h0a", 0x810: "h0a",
    0x829: "t", 0x82B: "", 0x82C: "j", 0x82D: "j", 0x82E: "j", 0x82F: "",
    0x830: "j", 0x831: "j", 0x832: "j", 0x833: "j", 0x838: "j", 0x839: "j",
    0x834: "ha", 0x835: "ha", 0x836: "t", 0x837: "fho",
    0x83A: "l", 0x83B: "j", 0x83C: "j", 0x83D: "j",
    0x83E: "", 0x83F: "",
    0x840: "s", 0x841: "", 0x842: "s",
    0x843: "j", 0x844: "", 0x845: "j", 0x846: "", 0x847: "j",
    0x850: "c",
}
# binary / unary ops carry no operands
for _base in (0x100, 0x108, 0x110, 0x118, 0x120, 0x128, 0x130, 0x138, 0x140,
              0x148, 0x150, 0x158, 0x160, 0x168, 0x170, 0x178, 0x180, 0x188):
    for _k in range(6):
        OPCODES[_base + _k] = ""
for _base in (0x1B0, 0x1B8, 0x1C0, 0x1C8, 0x1D0, 0x1D8, 0x1E0, 0x1E8, 0x1F0,
              0x1F8, 0x200, 0x210, 0x218, 0x220, 0x228, 0x230, 0x238, 0x240,
              0x248, 0x250, 0x258, 0x260,
              0x270, 0x278, 0x280, 0x288, 0x290, 0x298, 0x2A0, 0x2A8, 0x2B0,
              0x2B8, 0x2C0, 0x2D0, 0x2D8, 0x2E0, 0x2E8, 0x2F0, 0x2F8, 0x300,
              0x308, 0x310, 0x318, 0x320):
    for _k in range(6):
        OPCODES[_base + _k] = "fho"
for _v in (0x190, 0x191, 0x198, 0x1A0, 0x1A1, 0x1A8, 0x1A9):
    OPCODES[_v] = ""


class Instruction:
    __slots__ = ("op", "offset", "string", "raw", "int_value", "float_value", "hash_")


def disassemble(bytecode: bytes) -> list[Instruction]:
    """Walk the instruction stream; only the operands needed for text are kept."""
    out: list[Instruction] = []
    at, n = 0, len(bytecode)
    while at + 2 <= n:
        start = at
        op = bytecode[at] | (bytecode[at + 1] << 8)
        at += 2
        enc = OPCODES.get(op)
        ins = Instruction()
        ins.op = op
        ins.offset = start
        ins.string = None
        ins.raw = None
        ins.int_value = None
        ins.float_value = None
        ins.hash_ = None
        if enc is None:
            raise ValueError(f"unknown opcode {op:#06x} at {start:#x}")
        try:
            for c in enc:
                if c == "t":
                    cnt = bytecode[at] | (bytecode[at + 1] << 8)
                    at += 2 + cnt
                elif c == "s":
                    size = bytecode[at] | (bytecode[at + 1] << 8)
                    at += 2
                    raw = bytecode[at:at + size]
                    at += size
                    if raw and raw[-1] == 0:
                        raw = raw[:-1]
                    ins.raw = raw
                    ins.string = raw.decode("cp932", "replace")
                elif c in "fa":
                    at += 2
                elif c == "h":
                    ins.hash_ = struct.unpack("<I", bytecode[at:at + 4])[0]
                    at += 4
                elif c == "l":
                    at += 2
                elif c == "o":
                    at += 2
                elif c == "0":
                    at += 4
                elif c == "i":
                    ins.int_value = struct.unpack("<i", bytecode[at:at + 4])[0]
                    at += 4
                elif c == "r":
                    ins.float_value = struct.unpack("<f", bytecode[at:at + 4])[0]
                    at += 4
                elif c == "j":
                    at += 4
                elif c == "c":
                    cnt = bytecode[at] | (bytecode[at + 1] << 8)
                    at += 2 + 4 * cnt
                else:
                    raise ValueError(f"bad encoding {c!r}")
        except IndexError:
            break
        out.append(ins)
        if at <= start:
            break
    return out


def text_lines(script: "Mjo") -> list[str]:
    """Every `text` (0x840) string in the script, in execution order."""
    script.decrypt()
    return [i.string for i in disassemble(script.bytecode()) if i.op == 0x840 and i.string]


def main(argv: list[str]) -> int:
    for a in argv:
        p = Path(a)
        blob = p.read_bytes()
        if blob[:8] == b"MajiroAr":
            for e in read_arc(blob):
                print(f"{e.name}\t{e.size}")
        else:
            print("\n".join(text_lines(Mjo(blob))))
    return 0


if __name__ == "__main__":
    import sys

    raise SystemExit(main(sys.argv[1:]))


# ------------------------------------------------------------------ archive

class MjEntry:
    __slots__ = ("name", "hash", "offset", "size")


def read_arc(blob: bytes) -> list[MjEntry]:
    magic = blob[:16]
    if not magic.startswith(b"MajiroArc"):
        raise ValueError(f"not a MajiroArc archive: {magic!r}")
    count, name_off, data_off = struct.unpack("<III", blob[16:28])
    is_v3 = magic.startswith(b"MajiroArcV3") or (count > 0 and name_off == 28 + count * 16)
    entry_fmt = "<QII" if is_v3 else "<III"
    entry_size = 16 if is_v3 else 12
    out: list[MjEntry] = []
    at = 28
    raw = []
    for _ in range(count):
        h, off, size = struct.unpack(entry_fmt, blob[at:at + entry_size])
        at += entry_size
        raw.append((h, off, size))
    pos = name_off
    for h, off, size in raw:
        end = blob.index(b"\0", pos)
        e = MjEntry()
        e.name = blob[pos:end].decode("cp932", "replace")
        e.hash, e.offset, e.size = h, off, size
        pos = end + 1
        out.append(e)
    return out


def arc_base(blob: bytes) -> int:
    return struct.unpack("<I", blob[20:24])[0]


# --------------------------------------------------------------- script

class Mjo:
    """One `MajiroObj` script; call `.decrypt()` before reading strings."""

    def __init__(self, data: bytes):
        if not data.startswith(b"MajiroObj"):
            raise ValueError(f"not a MajiroObj script: {data[:12]!r}")
        self.data = bytearray(data)
        self.encrypted = data[9:10] == b"X"   # 'MajiroObjX1.000' vs 'MajiroObjV1.000'
        self.entry_point, self.skip_flag, self.offset_count = struct.unpack("<III", data[0x10:0x1C])
        self.table_end = 0x1C + self.offset_count * 8
        self.bytecode_size = struct.unpack("<I", data[self.table_end:self.table_end + 4])[0]
        self.bytecode_off = self.table_end + 4

    def decrypt(self) -> None:
        """Majiro `MajiroObjX` bytecode crypt: XOR with the flattened CRC32 table.

        `Crc.Crypt32` (AtomCrafty/MajiroTools) builds a 1024-byte key from the
        256-entry CRC32 (poly 0xEDB88320) LUT serialised as little-endian u32s and
        XORs the whole bytecode with it, position for position.  This is a *fixed*
        key, not per-game, which is why no `start.mjo` lookup is needed.
        """
        if not self.encrypted:
            return
        start = self.bytecode_off
        end = min(len(self.data), start + self.bytecode_size)
        for i in range(start, end):
            self.data[i] ^= CRYPT32[(i - start) & 0x3FF]
        self.encrypted = False

    def bytecode(self) -> bytes:
        return bytes(self.data[self.bytecode_off:self.bytecode_off + self.bytecode_size])

    # ---- string sweep -------------------------------------------------
    def strings(self, min_chars: int = 2) -> list[str]:
        """Recover every `LL LL <cp932> 00` string in the bytecode.

        Majiro stores scenario text as plain cp932 with a 16-bit length that
        includes the terminator.  We scan for length prefixes whose declared
        size lands exactly on a NUL, which almost never happens by accident.
        """
        bc = self.bytecode()
        out: list[str] = []
        n = len(bc)
        i = 0
        while i + 2 < n:
            ln = bc[i] | (bc[i + 1] << 8)
            if 3 <= ln <= 0x7FFF and i + 2 + ln <= n and bc[i + 2 + ln - 1] == 0:
                raw = bc[i + 2:i + 2 + ln - 1]
                if _looks_like_text(raw):
                    try:
                        s = raw.decode("cp932")
                    except UnicodeDecodeError:
                        i += 1
                        continue
                    if _char_count(s) >= min_chars:
                        out.append(s)
                        i += 2 + ln
                        continue
            i += 1
        return out


def _looks_like_text(raw: bytes) -> bool:
    if not raw:
        return False
    ctrl = sum(1 for b in raw if b < 0x20 and b not in (0x0A, 0x0D))
    if ctrl:
        return False
    high = sum(1 for b in raw if b >= 0x80)
    return high * 2 >= len(raw) or _has_japanese_bytes(raw)


def _has_japanese_bytes(raw: bytes) -> bool:
    # cp932 hiragana/katakana sit in 0x81-0x84, 0x88-0x97, 0xE0-0xEA lead ranges
    return any(0x81 <= b <= 0x84 or 0x88 <= b <= 0x9F or 0xE0 <= b <= 0xEA for b in raw)


def _char_count(s: str) -> int:
    return sum(1 for c in s if "\u3040" <= c <= "\u30ff" or "\u4e00" <= c <= "\u9fff")


DIALOGUE = re.compile(r"^([^「『\n]{1,24})[「『](.+)[』」]$", re.S)


def split_line(s: str) -> dict:
    s = s.replace("\r\n", "\n").strip()
    m = DIALOGUE.match(s)
    if m:
        return {"kind": "speech", "speaker": m.group(1).strip(), "text": m.group(2).strip()}
    return {"kind": "narration", "speaker": "", "text": s}
