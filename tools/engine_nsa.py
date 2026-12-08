#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Read NScripter `.nsa` archives and pull out the embedded scripts.

NSA layout (uncompressed index variant)
---------------------------------------
    u8      index_length_fixed        length of each fixed-size index record
    then N records of that size:
        name  (57 bytes, NUL padded, CP932)
        pad   to the record's offset/len fields
        u32   offset
        u32   length

When byte 0 is 0 the index is a zlib stream instead, which is handled too.

Scripts inside are `.txt` (NScripter source) or `.dat`; the text is CP932 and
obeys the same NScripter rules already implemented in engine_nscripter.
"""
from __future__ import annotations

from dataclasses import dataclass
import struct
import zlib
from pathlib import Path

NAME_LEN = 57


@dataclass(frozen=True)
class NsaEntry:
    name: str
    comp: int
    offset: int
    clen: int
    ulen: int


class StandardNsa:
    """Reader for standard big-endian NScripter `.nsa` archives.

    Header:
        >HI     count, data_off
    Index records (count times):
        bytes   CP932 NUL-terminated relative path
        >BIII   comp, offset (relative to data_off), clen, ulen
    """

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.count = 0
        self.data_off = 0
        self.entries: list[NsaEntry] = []
        self._by_norm: dict[str, NsaEntry] = {}
        self._parse_index()

    @staticmethod
    def _norm(name: str) -> str:
        return name.replace("/", "\\").lstrip("\\").lower()

    def _parse_index(self) -> None:
        with self.path.open("rb") as fh:
            hdr = fh.read(6)
            if len(hdr) < 6:
                raise ValueError(f"Truncated NSA header: {self.path}")
            self.count, self.data_off = struct.unpack(">HI", hdr)
            index_bytes = fh.read(max(0, self.data_off - 6))
        pos = 0
        n = len(index_bytes)
        for _ in range(self.count):
            nul = index_bytes.find(b"\x00", pos)
            if nul < 0 or nul + 1 + 13 > n:
                raise ValueError(f"Corrupt NSA index in {self.path} at offset {pos}")
            name = index_bytes[pos:nul].decode("cp932", "replace")
            comp, offset, clen, ulen = struct.unpack_from(">BIII", index_bytes, nul + 1)
            entry = NsaEntry(name=name, comp=comp, offset=offset, clen=clen, ulen=ulen)
            self.entries.append(entry)
            self._by_norm[self._norm(name)] = entry
            pos = nul + 1 + 13

    def list_entries(self, prefix: str = "") -> list[NsaEntry]:
        if not prefix:
            return list(self.entries)
        pfx = self._norm(prefix)
        return [e for e in self.entries if self._norm(e.name).startswith(pfx)]

    def get_entry(self, name: str) -> NsaEntry | None:
        return self._by_norm.get(self._norm(name))

    def read_entry(self, name_or_entry: str | NsaEntry) -> bytes:
        entry = name_or_entry if isinstance(name_or_entry, NsaEntry) else self.get_entry(name_or_entry)
        if entry is None:
            raise KeyError(f"Entry not found in {self.path}: {name_or_entry!r}")
        with self.path.open("rb") as fh:
            fh.seek(self.data_off + entry.offset)
            raw = fh.read(entry.clen)
        if entry.comp == 0:
            return raw
        if entry.comp == 2:
            return zlib.decompress(raw)
        raise NotImplementedError(
            f"Unsupported NSA compression type {entry.comp} for {entry.name!r}"
        )


def read_index(raw: bytes, total: int | None = None) -> list[tuple[str, int, int]]:
    total = total if total is not None else len(raw)
    if len(raw) < 16:
        return []
    first = raw[0]
    entries: list[tuple[str, int, int]] = []
    if first == 0:
        # compressed index: u32 length then zlib payload
        size = struct.unpack_from("<I", raw, 1)[0]
        try:
            idx = zlib.decompress(raw[5 : 5 + size])
        except zlib.error:
            idx = zlib.decompressobj().decompress(raw[5:])
        pos = 0
        while pos + NAME_LEN + 8 <= len(idx):
            name = idx[pos : pos + NAME_LEN].split(b"\x00", 1)[0].decode("cp932", "replace")
            off, ln = struct.unpack_from("<II", idx, pos + NAME_LEN)
            entries.append((name, off, ln))
            pos += NAME_LEN + 8
        return entries
    # uncompressed: fixed-size records
    rec = first
    pos = 1
    while pos + rec <= len(raw):
        block = raw[pos : pos + rec]
        name = block[:NAME_LEN].split(b"\x00", 1)[0].decode("cp932", "replace")
        try:
            off, ln = struct.unpack_from("<II", block, rec - 8)
        except struct.error:
            break
        if name and 0 < off < total and off + ln <= total:
            entries.append((name, off, ln))
        pos += rec
    return entries


def index_of(path: Path) -> list[tuple[str, int, int]]:
    """Read only the head of the archive and parse the index from it."""
    size = path.stat().st_size
    with path.open("rb") as fh:
        head = fh.read(min(1 << 20, size))          # index lives at the start
    entries = read_index(head, total=size)
    if not entries and size > len(head):
        with path.open("rb") as fh:
            head = fh.read(min(16 << 20, size))
        entries = read_index(head, total=size)
    return entries


def iter_scripts(path: Path):
    """Yield (name, bytes) for every text-ish entry, reading only those bytes."""
    size = path.stat().st_size
    with path.open("rb") as fh:
        head = fh.read(min(1 << 20, size))
        entries = read_index(head, total=size)
        if not entries:
            fh.seek(0)
            head = fh.read(min(16 << 20, size))
            entries = read_index(head, total=size)
        for name, off, ln in entries:
            low = name.lower()
            if not low.endswith((".txt", ".dat", ".nscript", ".ks")):
                continue
            fh.seek(off)
            yield name, fh.read(ln)


if __name__ == "__main__":
    import sys

    p = Path(sys.argv[1])
    raw = p.read_bytes()
    idx = read_index(raw)
    print(f"{p.name}: {len(idx)} entries")
    exts: dict[str, int] = {}
    for n, _o, _l in idx:
        e = Path(n).suffix.lower() or "(none)"
        exts[e] = exts.get(e, 0) + 1
    for e, c in sorted(exts.items(), key=lambda kv: -kv[1])[:10]:
        print(f"   {e:<10} {c}")
    for n, _o, _l in idx[:6]:
        print("   ", n)
