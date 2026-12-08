#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""IGA0 archive reader (Innocent Grey: FLOWERS etc.).

Layout, confirmed against takko9ei/igaunpakr (python port of RikuKH3/igapack):

    0x00  "IGA0"
    0x04  u32  archive id (random-looking, per-file)
    0x08  u32  unknown (2 in FLOWERS 秋篇)
    0x0C  u32  unknown (2 in FLOWERS 秋篇)
    0x10  varint  entry-table length L, then L bytes of entry triples
          each entry = varint filename_pos, varint data_pos, varint data_size
          filename_pos is ABSOLUTE in the file; data_pos is relative to the
          start of the data block, which begins right after the name block.
          then varint name-block length N, then N bytes of names (each name is
          a run of varint character codes; a name ends where the next starts).
    data  each file's bytes are XORed with (i + 2) & 0xFF, i = index in file.

varint = 7 bits per byte, LSB-of-accumulator terminator, then >> 1.
"""
from __future__ import annotations

import struct
from pathlib import Path

MAGIC = b"IGA0"


def read_varint(buf: bytes, pos: int) -> tuple[int, int]:
    """Decode one 7-bit varint. Returns (value, new_pos)."""
    acc = 0
    while True:
        if pos >= len(buf):
            raise EOFError(f"varint ran past end at {pos}")
        b = buf[pos]
        pos += 1
        acc = ((acc << 7) | b) & 0xFFFFFFFF
        if acc & 1:
            return acc >> 1, pos


def write_varint(val: int) -> bytes:
    """Inverse of read_varint (kept for repacking experiments)."""
    val <<= 1
    out = bytearray()
    while True:
        out.append(val & 0x7F)
        val >>= 7
        if not val:
            break
    out.reverse()
    out[0] |= 0x01
    # The terminator bit is carried by the byte that ends the number; encoded
    # values above are emitted high-to-low, so patch the LAST byte instead.
    out[-1] |= 0x01
    return bytes(out)


def decrypt(data: bytes) -> bytes:
    return bytes((c ^ ((i + 2) & 0xFF)) for i, c in enumerate(data))


class IgaArchive:
    def __init__(self, path: str | Path | bytes):
        if isinstance(path, bytes):
            self.path = Path("<memory>")
            self.buf = path
        else:
            self.path = Path(path)
            self.buf = self.path.read_bytes()
        if self.buf[:4] != MAGIC:
            raise ValueError(f"{self.path.name}: not IGA0 (magic={self.buf[:4]!r})")
        self.archive_id = struct.unpack_from("<I", self.buf, 4)[0]
        self.version_a = struct.unpack_from("<I", self.buf, 8)[0]
        self.version_b = struct.unpack_from("<I", self.buf, 12)[0]
        tab_len, p = read_varint(self.buf, 0x10)
        tab = self.buf[p:p + tab_len]
        q = 0
        raw = []
        while q < len(tab):
            fn_pos, q = read_varint(tab, q)
            d_pos, q = read_varint(tab, q)
            d_size, q = read_varint(tab, q)
            raw.append((fn_pos, d_pos, d_size))
        p += tab_len
        name_len, p = read_varint(self.buf, p)
        self.name_block_pos = p
        self.data_block_pos = p + name_len
        self.entries = []
        # The first triple field turned out to be relative to the name block in
        # FLOWERS 秋篇 (the upstream port seeks it absolute — that is its quirk,
        # not the format). Detect which reading is self-consistent: relative
        # offsets must all be < name_len and the first one must be 0.
        self.relative_names = bool(raw) and raw[0][0] == 0 and all(
            t[0] < name_len for t in raw)
        for i, (fn_pos, d_pos, d_size) in enumerate(raw):
            if self.relative_names:
                start = self.name_block_pos + fn_pos
                end = (self.name_block_pos + raw[i + 1][0]) if i + 1 < len(raw) \
                    else self.name_block_pos + name_len
            else:
                start = fn_pos
                end = raw[i + 1][0] if i + 1 < len(raw) else self.name_block_pos + name_len
            name, _ = self._read_name(start, end)
            self.entries.append({"index": i, "name": name, "fn_pos": fn_pos,
                                 "data_pos": d_pos, "size": d_size})

    def _read_name(self, start: int, end: int) -> tuple[str, int]:
        s = []
        p = start
        while p < end:
            code, p = read_varint(self.buf, p)
            if code == 0:
                break
            s.append(chr(code))
        return "".join(s), p

    def read(self, entry: dict) -> bytes:
        off = self.data_block_pos + entry["data_pos"]
        return decrypt(self.buf[off:off + entry["size"]])

    def __len__(self) -> int:
        return len(self.entries)


def main(argv: list[str]) -> int:
    if not argv:
        print("usage: engine_iga.py <file.iga> [outdir]")
        return 1
    arc = IgaArchive(argv[0])
    print(f"{arc.path.name}: id=0x{arc.archive_id:08x} v={arc.version_a}/{arc.version_b} "
          f"entries={len(arc)} data_block=0x{arc.data_block_pos:x}")
    for e in arc.entries[:20]:
        print(f"  [{e['index']:4d}] {e['name']:<32} pos=0x{e['data_pos']:x} size={e['size']}")
    if len(argv) > 1:
        out = Path(argv[1])
        for e in arc.entries:
            p = out / e["name"].replace("\\", "/")
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(arc.read(e))
        print(f"wrote {len(arc.entries)} files to {out}")
    return 0


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv[1:]))
