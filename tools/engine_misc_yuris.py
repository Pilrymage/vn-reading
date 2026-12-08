#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""YU-RIS `YPF` archive reader (Maggot Baits and friends).

Header (all little-endian):

    0x00  'YPF\\0'
    0x04  u32 version          (0xF7 / 0x122 / 0x12C / 0x196 / 0x1D9 / 0x1E1 / 0x1F4 ...)
    0x08  u32 entry_count
    0x0C  u32 dir_size         == absolute offset where file data starts
    0x10  16 zero bytes
    0x20  directory starts

Directory entry (variable length, see `ScanDir` in GARbro ArcFormats/YuRis/ArcYPF.cs):

    u32  name hash (CRC32 of the plaintext name, only used for lookup)
    u8   name_len_enc      plain_len = DecryptLength(SwapTable, byte ^ 0xFF)
    ...  name bytes        XOR key, key guessed from name[-4] ^ '.'  (0xFF on this title)
    u8   file_type         0=ybn 1=bmp 2=png 3=jpg 4=gif 5=wav 6=ogg 7=psd 8=ycg
    u8   is_packed         1 => zlib stream
    u32  unpacked_size
    u32  packed_size
    u32  offset
    u32  adler32
    ...  extra_header_size bytes (4 when version >= 0x1D9, 8 when version == 0xDE)

`SwapTable` selection: version < 0x100 -> SwapTable04, 0x12C..0x195 -> SwapTable10,
otherwise SwapTable00.  On Maggot Baits (version 0x1E1 / 0x1EA) every observed
length byte maps to itself, i.e. the table is inert.

The scripts themselves are `.ybn` = `YSTB` containers, handled in
`engine_misc_ystb.py`.
"""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

SWAP00 = bytes([
    0x03, 0x48, 0x06, 0x35,
    0x0C, 0x10, 0x11, 0x19, 0x1C, 0x1E,
    0x09, 0x0B, 0x0D, 0x13, 0x15, 0x1B, 0x20, 0x23, 0x26, 0x29, 0x2C, 0x2F, 0x2E, 0x32,
])
SWAP04 = bytes([
    0x0C, 0x10, 0x11, 0x19, 0x1C, 0x1E,
    0x09, 0x0B, 0x0D, 0x13, 0x15, 0x1B, 0x20, 0x23, 0x26, 0x29, 0x2C, 0x2F, 0x2E, 0x32,
])
SWAP10 = bytes([
    0x09, 0x0B, 0x0D, 0x13, 0x15, 0x1B, 0x20, 0x23, 0x26, 0x29, 0x2C, 0x2F, 0x2E, 0x32,
])


def swap_table(version: int) -> bytes:
    if version < 0x100:
        return SWAP04
    if 0x12C <= version < 0x196:
        return SWAP10
    return SWAP00


def decrypt_length(table: bytes, value: int) -> int:
    try:
        pos = table.index(value)
    except ValueError:
        return value
    # neighbours are swapped: even index takes the next byte, odd takes the previous
    return table[pos + 1] if not pos & 1 else table[pos - 1]


class Entry:
    __slots__ = ("name", "type_id", "packed", "unpacked", "size", "offset", "crc")

    def __repr__(self) -> str:
        return f"<{self.name} type={self.type_id} packed={self.packed} {self.size}/{self.unpacked}>"


def read_index(path: Path) -> tuple[dict, list[Entry]]:
    with path.open("rb") as f:
        blob = f.read()
    if blob[:4] != b"YPF\x00":
        raise ValueError(f"{path}: not a YPF archive ({blob[:4]!r})")
    version, count, dir_size = struct.unpack("<III", blob[4:16])
    table = swap_table(version)
    extra = 4 if version >= 0x1D9 else (8 if version == 0xDE else 0)

    at = 0x20
    entries: list[Entry] = []
    key = 0
    guess_key = True
    for _ in range(count):
        nlen = decrypt_length(table, blob[at + 4] ^ 0xFF)
        if nlen == 0:
            break
        at += 5
        raw = bytearray(blob[at:at + nlen])
        at += nlen
        if guess_key:
            key = raw[nlen - 4] ^ ord(".")
            guess_key = False
        name = bytes(b ^ key for b in raw).decode("cp932", "replace")
        e = Entry()
        e.name = name
        e.type_id = blob[at]
        e.packed = blob[at + 1]
        e.unpacked, e.size, e.offset, e.crc = struct.unpack("<IIII", blob[at + 2:at + 18])
        at += 0x12 + extra
        entries.append(e)
    info = {
        "version": version,
        "count": count,
        "dir_size": dir_size,
        "parsed": len(entries),
        "end": at,
        "exact": at == dir_size and len(entries) == count,
        "key": key,
        "blob": blob,
    }
    return info, entries


def read_entry(blob: bytes, e: Entry) -> bytes:
    data = blob[e.offset:e.offset + e.size]
    if e.packed:
        try:
            data = zlib.decompress(data)
        except zlib.error:
            data = zlib.decompressobj().decompress(data)
    return data


def main(argv: list[str]) -> int:
    for a in argv:
        p = Path(a)
        info, entries = read_index(p)
        print(f"=== {p.name} version={info['version']:#x} count={info['count']} "
              f"parsed={info['parsed']} exact={info['exact']} key={info['key']:#x}")
        exts: dict[str, int] = {}
        for e in entries:
            ext = e.name.rsplit(".", 1)[-1].lower()
            exts[ext] = exts.get(ext, 0) + 1
        print("    extensions:", sorted(exts.items(), key=lambda kv: -kv[1]))
        for e in entries[:3]:
            print("   ", e)
    return 0


if __name__ == "__main__":
    import sys

    raise SystemExit(main(sys.argv[1:]))
