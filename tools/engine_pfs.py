#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Artemis / AdvHD `.pfs` archive reader (pf6 + pf8).

Layout (little-endian), see https://sakari.top/posts/2025/artemis-pfs/ :

    u8[3]  magic  "pf8" | "pf6"
    u32    index_size          (bytes from 0x07 to end of index)
    u32    file_count      N
    ...    N x entry:
               u32 name_len
               u8[name_len] name          (CP932 or UTF-8, trailing NUL included)
               u32 separator              (0)
               u32 data_offset            (absolute)
               u32 data_size
    u32    size_count (N+1)
    u64[]  size_offsets
    …

`pf8` encrypts every payload with a repeating 20-byte XOR key =
sha1(index bytes at 0x07 .. 0x07+index_size), key stream restarting at 0
for each file.  `pf6` payloads are plain.

AdvHD/Artemis scripts are `.ast` (a brace/`=` mini-language) — not `.ws2`;
`.ws2` belongs to the older WillPlus AdvHD engine, these titles are Artemis.
"""
from __future__ import annotations

import hashlib
import struct
from pathlib import Path


class PfsEntry:
    __slots__ = ("name", "offset", "size")

    def __init__(self, name: str, offset: int, size: int):
        self.name = name
        self.offset = offset
        self.size = size

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<{self.name} {self.size}B @{self.offset}>"


def _decode_name(raw: bytes) -> str:
    raw = raw.rstrip(b"\x00")
    for enc in ("utf-8", "cp932"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("cp932", "replace")


class PfsArchive:
    """Random-access reader; only the index is held in memory."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.fh = open(self.path, "rb")
        head = self.fh.read(11)
        if len(head) < 11 or head[:3] not in (b"pf8", b"pf6"):
            raise ValueError(f"{self.path.name}: not a pfs archive ({head[:3]!r})")
        self.magic = head[:3].decode()
        self.index_size, count = struct.unpack_from("<II", head, 3)
        self.fh.seek(7)
        index = self.fh.read(self.index_size)
        self.key = hashlib.sha1(index).digest() if self.magic == "pf8" else b""
        self.entries: list[PfsEntry] = []
        pos = 4  # index[0:4] is the file count, entries start at 0x0B
        for _ in range(count):
            if pos + 16 > len(index):
                break
            nlen = struct.unpack_from("<I", index, pos)[0]
            if nlen == 0 or nlen > 512:
                break
            name = _decode_name(index[pos + 4: pos + 4 + nlen])
            off, size = struct.unpack_from("<II", index, pos + 8 + nlen)
            self.entries.append(PfsEntry(name, off, size))
            pos += 16 + nlen
        self.by_name = {e.name: e for e in self.entries}

    # -- io -------------------------------------------------------------
    def read_entry(self, entry: PfsEntry | str) -> bytes:
        if isinstance(entry, str):
            entry = self.by_name[entry]
        self.fh.seek(entry.offset)
        raw = self.fh.read(entry.size)
        if self.magic == "pf8":
            key = self.key
            return bytes(b ^ key[i % 20] for i, b in enumerate(raw))
        return raw

    def find(self, *suffixes: str) -> list[PfsEntry]:
        sufs = tuple(s.lower() for s in suffixes)
        return [e for e in self.entries if e.name.lower().endswith(sufs)]

    def listdir(self) -> str:
        lines = [f"{self.path.name}  {self.magic}  {len(self.entries)} files  "
                 f"{self.index_size}B index"]
        for e in sorted(self.entries, key=lambda x: -x.size):
            lines.append(f"  {e.size:>12,}  {e.name}")
        return "\n".join(lines)


def open_pfs(path: str | Path) -> PfsArchive:
    return PfsArchive(path)


if __name__ == "__main__":
    import sys

    for p in sys.argv[1:]:
        print(open_pfs(p).listdir())
