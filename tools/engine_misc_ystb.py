#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""YU-RIS `YSTB` compiled-script reader.

Layout (little-endian, straight from VNTranslationTools'
`Scripts/Yuris/Notes.txt` and `YurisScenarioScript.cs`):

    0x00  'YSTB'
    0x04  u32 version
    0x08  u32 num_instructions
    0x0C  u32 instructions_size   == num_instructions * 4
    0x10  u32 descriptor_size     (multiple of 12)
    0x14  u32 values_size
    0x18  u32 line_numbers_size
    0x1C  u32 padding
    0x20  Instruction[num_instructions]        4 bytes each
              u8 opcode, u8 num_attributes, u8 ?, u8 padding
          AttributeDescriptor[descriptor_size / 12]
              i16 id, i16 type(1=int 2=double 3=string), i32 size, i32 offset_in_values
          values[values_size]
          line_numbers[line_numbers_size / 4]

The first 0x18 bytes are xor'd with `key` and the key itself sits at
`descriptor_off + 8`.  Commands own consecutive attributes, so walking the
command list tells you which attribute belongs to which command; only the
`WORD` / `_` / `RETURNCODE` / `GOSUB`(ES.CHAR.NAME|ES.SEL.SET) commands carry
dialogue in their first attribute.

Text lives in the "expression" attributes as either

    * a `pushstring` blob: 4D <u16 len> <len bytes, quoted>
    * a `$_CHR` indexation chain, one 0xEF-prefixed control byte per element

and `EF F0` inside them is a hard line break (becomes \\r\\n after decoding).
"""
from __future__ import annotations

import re
import struct

OP_PUSHSTRING = 0x4D
OP_PREPARE_VAR_INDEX = 0x56
OP_PUSH_INT16 = 0x57
OP_PERFORM_VAR_INDEX = 0x29
OP_ADD = 0x2B

# 0xEF control codes -> what the runtime renders
CTRL = {0xF0: "\r\n", 0xF2: "\\p", 0xF3: "\\c", 0xF5: "\\u"}


class Descriptor:
    __slots__ = ("id", "type", "size", "offset")


class Attr:
    __slots__ = ("id", "type", "size", "offset", "value_off")


def _utf16(b: bytes) -> None:
    pass


class Ystb:
    def __init__(self, data: bytes):
        if data[:4] != b"YSTB":
            raise ValueError(f"not a YSTB script: {data[:4]!r}")
        self.data = bytearray(data)
        (self.version, self.num_instr, self.instr_size, self.desc_size,
         self.values_size, self.lines_size, _pad) = struct.unpack("<7I", data[4:32])
        self.desc_off = 0x20 + self.instr_size
        self.values_off = self.desc_off + self.desc_size
        self.lines_off = self.values_off + self.values_size
        self.key = 0
        if self.desc_size > 0:
            self.key = struct.unpack("<I", bytes(self.data[self.desc_off + 8:self.desc_off + 12]))[0]
        if self.key:
            at = 0x20
            for so in range(0xC, 0x1C, 4):
                size = struct.unpack("<I", bytes(self.data[so:so + 4]))[0]
                kb = struct.pack("<I", self.key)
                for i in range(size):
                    self.data[at + i] ^= kb[i & 3]
                at += size

    # ---------------------------------------------------------------- readers
    def instructions(self):
        for i in range(self.num_instr):
            at = 0x20 + i * 4
            yield self.data[at], self.data[at + 1], self.data[at + 2], self.data[at + 3]

    def descriptors(self):
        for at in range(self.desc_off, self.values_off, 12):
            did, dtype, size, off = struct.unpack("<hhiI", bytes(self.data[at:at + 12]))
            d = Descriptor()
            d.id, d.type, d.size, d.offset = did, dtype, size, off
            yield d

    def raw_value(self, d: Descriptor) -> bytes:
        at = self.values_off + d.offset
        return bytes(self.data[at:at + d.size])

    # -------------------------------------------------------------- decoders
    def _decode_pushstring(self, raw: bytes) -> str | None:
        if len(raw) < 3 or raw[0] != OP_PUSHSTRING:
            return None
        n = struct.unpack("<H", raw[1:3])[0]
        if 3 + n != len(raw):
            return None
        s = raw[3:3 + n].decode("cp932", "replace")
        if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'`":
            s = s[1:-1]
        return s.replace("\\n", "\n")

    def _decode_chr(self, raw: bytes) -> str | None:
        idx, add = 15, 3
        if len(raw) < idx * 2 + add or (len(raw) - idx) % ((idx + add) * 2) != idx + add:
            return None
        if raw[0] != OP_PREPARE_VAR_INDEX:
            return None
        chr_var = struct.unpack("<h", raw[4:6])[0]
        codes = bytearray()
        off = 0
        count = 1 + (len(raw) - idx) // (idx + add)
        for i in range(count):
            if (raw[off] != OP_PREPARE_VAR_INDEX
                    or struct.unpack("<h", raw[off + 4:off + 6])[0] != chr_var
                    or raw[off + 6] != OP_PUSH_INT16
                    or raw[off + 11] != OP_PERFORM_VAR_INDEX):
                return None
            cp = struct.unpack("<H", raw[off + 9:off + 11])[0]
            if cp > 0xFF or (i % 2 == 0 and cp != 0xEF):
                return None
            codes.append(cp)
            off += idx
            if i > 0:
                if raw[off] != OP_ADD:
                    return None
                off += add
        return _control_to_text(codes)

    def attr_text(self, d: Descriptor) -> str | None:
        # `type` is only a loose hint.  On this title (YSTB 0x1E1) the body text of
        # a WORD command sits in an attribute declared type 0 (Raw) as an unquoted
        # cp932 blob, while expression attributes carry a `pushstring` opcode.
        raw = self.raw_value(d)
        if not raw:
            return None
        if raw[0] in (OP_PUSHSTRING, OP_PREPARE_VAR_INDEX):
            expr = self._decode_pushstring(raw) or self._decode_chr(raw)
            if expr is not None:
                return expr
        plain = _control_to_text(raw)
        if "\ufffd" in plain:
            return None
        return plain

    def commands(self):
        """Yield (opcode, num_attributes, [Descriptor...]) with attributes attached."""
        descs = list(self.descriptors())
        n = 0
        for opcode, nattr, _x, _p in self.instructions():
            group = descs[n:n + nattr]
            n += nattr
            yield opcode, nattr, group


def _control_to_text(codes: bytes) -> str:
    """Replace 0xEF xx control pairs, keeping cp932 lead-byte pairs intact."""
    out = bytearray()
    i = 0
    n = len(codes)
    while i < n:
        b = codes[i]
        if b == 0xEF and i + 1 < n and codes[i + 1] in CTRL:
            out.extend(CTRL[codes[i + 1]].encode("cp932"))
            i += 2
            continue
        step = 2 if (0x81 <= b <= 0x9F or 0xE0 <= b <= 0xFC) else 1
        out.extend(codes[i:i + step])
        i += step
    return out.decode("cp932", "replace")


# --------------------------------------------------------------- command list
class CommandList:
    """`ysc.ybn` (YSCM): command id -> name, and attribute ids per command."""

    def __init__(self, data: bytes):
        if data[:4] != b"YSCM":
            raise ValueError(f"not a command list: {data[:4]!r}")
        self.names: dict[int, str] = {}
        self.attrs: dict[int, dict[str, int]] = {}
        at = 16
        num = struct.unpack("<I", data[8:12])[0]
        for cid in range(num):
            name, at = _sz(data, at)
            nattr = data[at]
            at += 1
            table: dict[str, int] = {}
            for aid in range(nattr):
                aname, at = _sz(data, at)
                table.setdefault(aname, aid)
                at += 2
            self.names[cid] = name
            self.attrs[cid] = table
        self.names_inv = {v: k for k, v in self.names.items()}


def _sz(data: bytes, at: int) -> tuple[str, int]:
    end = data.index(0, at)
    return data[at:end].decode("cp932", "replace"), end + 1


DIALOGUE_RE = re.compile(r"^(?P<name>[^「『（]{1,24})[「『](?P<text>.+)[』」]$", re.S)


def _attr_string(script: "Ystb", d: Descriptor) -> str:
    """Literal cp932 string carried by an attribute, or '' when it is not one.

    Only attributes whose declared type is Raw / string-ish are considered;
    integers and doubles are skipped because decoding them as text produces
    plausible-looking noise.
    """
    if d.type not in (0, 3, 257, 258, 259):
        return ""
    return (script.attr_text(d) or "").strip()


def extract_lines(script: "Ystb", cmds: "CommandList") -> list[dict]:
    """Pull dialogue/narration out of one YSTB script.

    On YSTB 0x1E1 (Maggot Baits) the scenario text is the single Raw attribute
    of a `WORD` command:

        WORD (0x6A)  attr0 = narration, or 名前「セリフ」
        _    (0x6E)  attr0 = a control / page-break string, not dialogue
        MENU (0x3F)  attr NAME = a choice option

    Anything else (`GOSUB`, `LET`, `INT`, `IF`) only carries identifiers.
    """
    word_id = cmds.names_inv.get("WORD")
    menu_id = cmds.names_inv.get("MENU")
    out: list[dict] = []
    for opcode, _n, group in script.commands():
        if not group:
            continue
        if opcode == word_id:
            s = _attr_string(script, group[0])
            if s:
                out.append(_split_speaker(s))
        elif opcode == menu_id:
            names = cmds.attrs.get(menu_id, {})
            idx = names.get("NAME", 1)
            if idx < len(group):
                s = _attr_string(script, group[idx])
                if s and len(s) > 1:
                    out.append({"kind": "choice", "speaker": "", "text": s})
    return out


def _split_speaker(s: str) -> dict:
    s = s.replace("\r\n", "\n").strip()
    m = DIALOGUE_RE.match(s)
    if m:
        return {"kind": "speech", "speaker": m.group("name").strip(),
                "text": m.group("text").strip()}
    return {"kind": "narration", "speaker": "", "text": s}
