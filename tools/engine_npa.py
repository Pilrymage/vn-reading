#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Nitro+ `.npa` resource archive reader (N2System container).

Header and entry layout follow `nipa.c` (Wilhansen/nipa, the tool Nitro+ users
actually run), cross-checked against `029-Totono` / `058-Demonbane`:

    header, 0x29 bytes
      0x00  7  "NPA\\x01\\x00\\x00\\x00"
      0x07  4  key1
      0x0B  4  key2
      0x0F  1  compress  (1 = every file zlib-deflated)
      0x10  1  encrypt   (1 = first 0x1000+len(name) bytes scrambled)
      0x11  4  totalcount (files + folders)
      0x15  4  foldercount
      0x19  4  filecount
      0x1D  8  null (the writer emits the literal "\\x00\\x23\\x65\\x6E\\x73\\x75\\x65\\x00")
      0x25  4  start = size of the entry table

    entry, 21+nlen bytes
      nlen u32 | name[nlen] (crypt()'d) | type u8 (1 folder / 2 file)
      fileid u32 | offset u32 | compsize u32 | origsize u32

    data base = 0x29 + start, and entry payload = base + offset.

The published npadoc.html disagrees (it claims `type` is a word and that
compress/encrypt sit right after the keys) — it describes the writer's *own*
variant, not what Nitro+ ships. Trust nipa.c, it round-trips these games.
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

MAGIC = b"NPA\x01\x00\x00\x00"
HEADER_LEN = 0x29


def _u32(buf: bytes, off: int) -> int:
    return struct.unpack_from("<I", buf, off)[0]


class NpaHeader:
    __slots__ = ("key1", "key2", "compressed", "encrypted", "total",
                 "folders", "files", "start")

    def __repr__(self):
        return (f"<Npa k1=0x{self.key1:08X} k2=0x{self.key2:08X} "
                f"total={self.total} files={self.files} dirs={self.folders} "
                f"start=0x{self.start:X} comp={self.compressed} "
                f"enc={self.encrypted}>")


def parse_header(buf: bytes) -> NpaHeader:
    if buf[:7] != MAGIC:
        raise ValueError(f"not an NPA archive: {buf[:8]!r}")
    h = NpaHeader()
    h.key1 = _u32(buf, 0x07)
    h.key2 = _u32(buf, 0x0B)
    h.compressed = buf[0x0F]
    h.encrypted = buf[0x10]
    h.total = _u32(buf, 0x11)
    h.folders = _u32(buf, 0x15)
    h.files = _u32(buf, 0x19)
    h.start = _u32(buf, 0x25)
    return h


def name_key(h: NpaHeader, index: int, pos: int) -> int:
    """`crypt(pos, index)` from nipa.c — 32-bit wrapping, LAMENTO differs.

    Totono/Demonbane are `key1*key2`; Lamento stores `key1+key2`. Both are
    tried by the caller, this is the `*` branch.
    """
    prod = (h.key1 * h.key2) & 0xFFFFFFFF
    delta = (0xFC * pos) & 0xFFFFFFFF
    for shift in (24, 16, 8, 0):
        delta = (delta - ((prod >> shift) & 0xFF)) & 0xFFFFFFFF
    for shift in (24, 16, 8, 0):
        delta = (delta - ((index >> shift) & 0xFF)) & 0xFFFFFFFF
    return delta & 0xFF


def decode_name(h: NpaHeader, index: int, raw: bytes, sum_keys: bool = False) -> str:
    if sum_keys:
        prod = (h.key1 + h.key2) & 0xFFFFFFFF
        out = bytearray(len(raw))
        for i, b in enumerate(raw):
            delta = (0xFC * i) & 0xFFFFFFFF
            for shift in (24, 16, 8, 0):
                delta = (delta - ((prod >> shift) & 0xFF)) & 0xFFFFFFFF
            for shift in (24, 16, 8, 0):
                delta = (delta - ((index >> shift) & 0xFF)) & 0xFFFFFFFF
            out[i] = (b + (delta & 0xFF)) & 0xFF
        return out.decode("cp932", "replace")
    out = bytearray(len(raw))
    for i, b in enumerate(raw):
        out[i] = (b + name_key(h, index, i)) & 0xFF
    return out.decode("cp932", "replace")


class NpaEntry:
    __slots__ = ("index", "name", "kind", "fileid", "offset", "csize", "osize")

    def __repr__(self):
        return f"<{self.name} {'dir' if self.kind == 1 else 'file'} {self.csize}/{self.osize} @{self.offset}>"

    @property
    def is_file(self) -> bool:
        return self.kind == 2


def parse_index(buf: bytes, sum_keys: bool = False) -> tuple[NpaHeader, list[NpaEntry]]:
    h = parse_header(buf)
    end = HEADER_LEN + h.start
    if end > len(buf):
        raise ValueError(f"index end 0x{end:X} past EOF 0x{len(buf):X}")
    entries: list[NpaEntry] = []
    pos = HEADER_LEN
    for i in range(h.total):
        if pos + 21 > end:
            break
        nlen = _u32(buf, pos)
        if nlen == 0 or nlen > 0x400 or pos + 21 + nlen > end:
            raise ValueError(f"entry {i} bad nlen={nlen} at 0x{pos:X} (index end 0x{end:X})")
        e = NpaEntry()
        e.index = i
        e.name = decode_name(h, i, buf[pos + 4 : pos + 4 + nlen], sum_keys)
        p = pos + 4 + nlen
        e.kind = buf[p]
        e.fileid = _u32(buf, p + 1)
        e.offset = _u32(buf, p + 5)
        e.csize = _u32(buf, p + 9)
        e.osize = _u32(buf, p + 13)
        entries.append(e)
        pos = p + 17
    return h, entries


def open_npa(path: str | Path) -> tuple[bytes, NpaHeader, list[NpaEntry]]:
    raw = Path(path).read_bytes()
    try:
        h, entries = parse_index(raw)
    except ValueError:
        h, entries = parse_index(raw, sum_keys=True)
    return raw, h, entries


def data_start(h: NpaHeader) -> int:
    return HEADER_LEN + h.start


def read_entry(raw: bytes, h: NpaHeader, e: NpaEntry) -> bytes:
    """Raw payload of one entry (still compressed/encrypted if flags say so)."""
    base = data_start(h) + e.offset
    return raw[base : base + e.csize]


def inflate(h: NpaHeader, blob: bytes) -> bytes:
    if not h.compressed:
        return blob
    return zlib.decompress(blob)


def read_entry_plain(raw: bytes, h: NpaHeader, e: NpaEntry, decrypt=None) -> bytes:
    blob = read_entry(raw, h, e)
    if h.encrypted and decrypt is not None:
        blob = decrypt(e.name, e.osize, bytearray(blob))
    return inflate(h, bytes(blob))


TEXT_EXT = {".nss", ".nut", ".txt", ".s", ".sc", ".asd", ".csv", ".tsv",
            ".ini", ".dat", ".ks", ".nsa"}


def text_entries(entries: list[NpaEntry]) -> list[NpaEntry]:
    return [e for e in entries
            if e.is_file and Path(e.name).suffix.lower() in TEXT_EXT]


if __name__ == "__main__":
    import sys
    import collections

    for arg in sys.argv[1:]:
        raw, h, entries = open_npa(arg)
        ext = collections.Counter(Path(e.name).suffix.lower()
                                  for e in entries if e.is_file)
        print(f"== {arg}")
        print(f"   {h}")
        print(f"   parsed={len(entries)} (header total={h.total}) "
              f"dataStart=0x{data_start(h):X} size=0x{len(raw):X}")
        print(f"   ext={dict(ext.most_common(12))}")
        for e in entries[:6]:
            print(f"   {e}")
