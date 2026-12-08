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


def decode_spb(raw: bytes) -> bytes:
    """Decode NScripter SPB (`comp=1`) bitstream into uncompressed 24-bit BMP bytes."""
    if len(raw) < 5:
        raise ValueError("Truncated SPB stream")
    w, h = struct.unpack_from(">HH", raw, 0)
    if w == 0 or h == 0:
        raise ValueError(f"Invalid SPB dimensions {w}x{h}")
    n = w * h
    pos = 4
    bb = 0
    bc = 0
    rl = len(raw)

    planes: list[bytearray] = []
    for _ in range(3):
        buf = bytearray(n)
        while bc < 8:
            bb = ((bb << 8) | (raw[pos] if pos < rl else 0)) & 0xFFFF
            pos += 1
            bc += 8
        bc -= 8
        c = (bb >> bc) & 0xFF
        bb &= (1 << bc) - 1
        buf[0] = c
        cnt = 1
        while cnt < n:
            while bc < 3:
                bb = ((bb << 8) | (raw[pos] if pos < rl else 0)) & 0xFFFF
                pos += 1
                bc += 8
            bc -= 3
            t = (bb >> bc) & 7
            bb &= (1 << bc) - 1
            if t == 0:
                end = cnt + 4
                if end <= n:
                    buf[cnt:end] = bytes([c]) * 4
                else:
                    buf[cnt:n] = bytes([c]) * (n - cnt)
                cnt = end
                continue
            if t == 7:
                while bc < 1:
                    bb = ((bb << 8) | (raw[pos] if pos < rl else 0)) & 0xFFFF
                    pos += 1
                    bc += 8
                bc -= 1
                m = ((bb >> bc) & 1) + 1
                bb &= (1 << bc) - 1
            else:
                m = t + 2
            mask = (1 << m) - 1
            if m == 8:
                for _ in range(4):
                    while bc < 8:
                        bb = ((bb << 8) | (raw[pos] if pos < rl else 0)) & 0xFFFF
                        pos += 1
                        bc += 8
                    bc -= 8
                    c = (bb >> bc) & 0xFF
                    bb &= (1 << bc) - 1
                    if cnt < n:
                        buf[cnt] = c
                    cnt += 1
            else:
                for _ in range(4):
                    while bc < m:
                        bb = ((bb << 8) | (raw[pos] if pos < rl else 0)) & 0xFFFF
                        pos += 1
                        bc += 8
                    bc -= m
                    k = (bb >> bc) & mask
                    bb &= (1 << bc) - 1
                    c = (c + (k >> 1) + 1 if (k & 1) else c - (k >> 1)) & 0xFF
                    if cnt < n:
                        buf[cnt] = c
                    cnt += 1
        # Un-zigzag even (L->R) / odd (R->L) top-down rows
        fixed = bytearray(n)
        for y in range(h):
            s = y * w
            row = buf[s : s + w]
            fixed[s : s + w] = row[::-1] if (y & 1) else row
        planes.append(fixed)

    # Assemble bottom-up 24-bit BGR BMP (planes are B, G, R top-down)
    row_stride = (w * 3 + 3) & ~3
    pad_len = row_stride - w * 3
    img_size = row_stride * h
    out = bytearray(54 + img_size)
    struct.pack_into("<2sIHHI", out, 0, b"BM", 54 + img_size, 0, 0, 54)
    struct.pack_into("<IIIHHIIIIII", out, 14, 40, w, h, 1, 24, 0, img_size, 0, 0, 0, 0)
    b_pl, g_pl, r_pl = planes
    # Interleave BGR per pixel using slice assignment for speed
    bgr_top = bytearray(n * 3)
    bgr_top[0::3] = b_pl
    bgr_top[1::3] = g_pl
    bgr_top[2::3] = r_pl
    row_bytes = w * 3
    for y in range(h):
        src_off = (h - 1 - y) * row_bytes
        dst_off = 54 + y * row_stride
        out[dst_off : dst_off + row_bytes] = bgr_top[src_off : src_off + row_bytes]
    return bytes(out)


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
        if entry.comp == 1:
            return decode_spb(raw)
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
