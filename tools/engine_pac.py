#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""SoftPal / Pal-engine `.pac` archive + `TEXT.DAT` / `SCRIPT.SRC` reader.

Used by Navel titles (時計仕掛けのレイライン, 魔女こいにっき). Signature
`PAC \\x00\\x00\\x00\\x00` + u32 file count.  Layout verified on 031 data.pac
(171 entries) and 099 data.pac (233 entries):

    0x0000  8   b"PAC \\x00\\x00\\x00\\x00"
    0x0008  4   u32 file_count
    0x000C  ..  zero padding up to the index
    0x0804  n*40  entries:
                   0x00  32  name, NUL padded, ASCII upper-case
                   0x20   4  u32 size
                   0x24   4  u32 absolute data offset
    0x0804+n*40  4  u32 = end of index (== 0x0804 + n*40 + 4)

Note the index starts at 2048+4 (not 2048) and the u32 written right after
the last entry is the index end, i.e. the offset of the first payload.

Payloads are *not* encrypted; TEXT.DAT carries a `$TEXT_LIST__` string table
followed by individually encrypted entries (see `pal_decrypt`).
"""
from __future__ import annotations

import struct
from pathlib import Path

PAC_HEADER = 2048
PAC_ENTRY = 40
# np.uint32(0x084DF873) ^ np.uint32(0xFF987DEE) == 0xF7D5A59D
PAL_XOR = 0x084DF873 ^ 0xFF987DEE


def _rol8(byte: int, shift: int) -> int:
    shift %= 8
    return ((byte << shift) | (byte >> (8 - shift))) & 0xFF


def pal_decrypt(data: bytes | bytearray) -> bytearray:
    """SoftPal `pal_file_decrypt`: byte-rotate then XOR every 4-byte dword.

    The reference implementation [luoyily/SoftPal-Tool] mutates only the first
    byte of each dword with a rotating left-shift, then XORs the resulting
    little-endian u32 with 0x084DF873 ^ 0xFF987DEE.  Idempotent for the region
    before offset 16, which stays plaintext (the `$TEXT_LIST__` tag).
    """
    buf = bytearray(data)
    shift = 4
    for i in range(16, len(buf) - 4, 4):
        buf[i] = _rol8(buf[i], shift)
        dword = int.from_bytes(buf[i:i + 4], "little") ^ PAL_XOR
        buf[i:i + 4] = dword.to_bytes(4, "little")
        shift += 1
    return buf


class PacEntry:
    __slots__ = ("name", "offset", "size")

    def __init__(self, name: str, offset: int, size: int):
        self.name = name
        self.offset = offset
        self.size = size

    def __repr__(self) -> str:  # pragma: no cover
        return f"<{self.name} {self.size}B @{self.offset}>"


class PacArchive:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.data = self.path.read_bytes()
        if self.data[:4] != b"PAC ":
            raise ValueError(f"{self.path.name}: not a PAC archive")
        count = struct.unpack_from("<I", self.data, 8)[0]
        self.entries: list[PacEntry] = []
        pos = PAC_HEADER + 4
        for _ in range(count):
            if pos + PAC_ENTRY > len(self.data):
                break
            name = self.data[pos:pos + 32].split(b"\x00")[0].decode("ascii", "replace")
            size, offset = struct.unpack_from("<II", self.data, pos + 32)
            self.entries.append(PacEntry(name, offset, size))
            pos += PAC_ENTRY
        self.by_name = {e.name: e for e in self.entries}

    def read(self, name: str) -> bytes:
        e = self.by_name[name]
        return self.data[e.offset:e.offset + e.size]

    def listdir(self) -> str:
        lines = [f"{self.path.name}  {len(self.entries)} files"]
        for e in sorted(self.entries, key=lambda x: -x.size):
            lines.append(f"  {e.size:>10,}  {e.name}")
        return "\n".join(lines)


def read_string_table(blob: bytes | bytearray) -> tuple[dict[int, str], int]:
    """Parse the `$TEXT_LIST__` block at the head of TEXT.DAT.

    Format (verified on 031/099 data.pac TEXT.DAT):

        b"$TEXT_LIST__"                     14 bytes
        u16 count                            number of strings
        count x (u32 id, u32 length, bytes)  length includes the NUL
    """
    if not blob.startswith(b"$TEXT_LIST__"):
        raise ValueError("no $TEXT_LIST__ tag")
    count = struct.unpack_from("<H", blob, 14)[0]
    pos = 16
    table: dict[int, str] = {}
    for _ in range(count):
        sid, slen = struct.unpack_from("<II", blob, pos)
        pos += 8
        raw = bytes(blob[pos:pos + slen]).rstrip(b"\x00")
        pos += slen
        table[sid] = raw.decode("cp932", "replace")
    return table, pos


def load_chs_table(path: str | Path) -> bytes:
    """`CHS.TBL` from a Chinese patch: 61440 u32-indexed u16 entries.

    Index is the SJIS character code (0x0000..0xEFFF), value is the GBK code
    that replaces it.  Zero means "fall back to CP932".
    """
    return Path(path).read_bytes()


def decode_sjis_to_gbk(raw: bytes, table: bytes) -> str:
    """Decode a CP932 byte string through the SJIS→GBK mapping table.

    Text in the Chinese patch keeps the *original* Shift-JIS byte codes but
    renders them with a GBK glyph table, so a plain `gbk` or `cp932` decode
    yields garbage; the mapping must be applied per character.
    """
    out: list[str] = []
    i = 0
    n = len(raw)
    while i < n:
        b = raw[i]
        if b < 0x80:
            out.append(chr(b))
            i += 1
            continue
        if 0xA1 <= b <= 0xDF:           # half-width katakana, unmapped
            out.append(bytes([b]).decode("cp932", "replace"))
            i += 1
            continue
        if i + 1 >= n:
            break
        code = (b << 8) | raw[i + 1]
        mapped = 0
        if (code * 2 + 2) <= len(table):
            mapped = struct.unpack_from("<H", table, code * 2)[0]
        if mapped:
            out.append(bytes([mapped >> 8, mapped & 0xFF]).decode("gbk", "replace"))
        else:
            out.append(raw[i:i + 2].decode("cp932", "replace"))
        i += 2
    return "".join(out)


# ---------------------------------------------------------------------------
# SCRIPT.SRC — Pal engine bytecode.  Only the pieces needed to pull text out.
# ---------------------------------------------------------------------------
# Longinus/Pal bytecode: u16 opcode + u16 arg.  The text-showing opcodes are
#   0x0011 / 0x0012 (dialogue, arg = string id), 0x0006 (select window),
#   0x000F / 0x0010 (name plate), 0x0013 / 0x0014 (narration variants).
TEXT_OPS = {0x11, 0x12}
NAME_OPS = {0x0F, 0x10}
SELECT_OP = 0x06


def scan_script(blob: bytes) -> list[tuple[int, int]]:
    """Return (opcode, arg) pairs for text/select/name opcodes.

    Heuristic: the bytecode stream is little-endian u16 pairs; a valid text
    call is `op u16, arg u16` where arg indexes the TEXT.DAT string table.
    """
    hits: list[tuple[int, int]] = []
    for i in range(0, len(blob) - 4, 2):
        op = struct.unpack_from("<H", blob, i)[0]
        if op in TEXT_OPS or op in NAME_OPS or op == SELECT_OP:
            arg = struct.unpack_from("<H", blob, i + 2)[0]
            hits.append((op, arg))
    return hits


if __name__ == "__main__":
    import sys

    for p in sys.argv[1:]:
        print(PacArchive(p).listdir())
