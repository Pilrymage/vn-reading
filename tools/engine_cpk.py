#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""CRI CPK (CpkArchive, LL3.24.00) reader -- MAGES "ROBOTICS;NOTES ELITE".

Format facts verified byte-by-byte against
``F:\\Galgame\\_extract\\036-Robotics;Notes\\ROBOTICS;NOTES ELITE\\*.cpk``
(and cross-checked with GARbro ``ArcFormats/Cri/ArcCPK.cs``).

Section chain
-------------
The archive is a chain of sections, each with a 16-byte header::

    +0x00  char[4]  magic   ("CPK ", "TOC ", "ITOC", "ETOC")
    +0x04  u32      flag    0x000000FF = plain, 0x00000000 = XOR-encrypted
    +0x08  u64      chunk_size (big endian; includes the 8-byte @UTF header)
    +0x10  bytes    chunk

The very first "CPK " chunk is a UTF table with exactly one row carrying
``TocOffset`` / ``ContentOffset`` / ``ItocOffset`` / ``EtocOffset`` / ``Align``
and a pile of CRI build fields.

UTF table (all integers BIG ENDIAN)
-----------------------------------
::

    +0x00  char[4] "@UTF"
    +0x04  u32     chunk_length
    +0x08  i32     rows_offset      (relative to chunk+8)
    +0x0C  i32     strings_offset   (+8 applied by the reader)
    +0x10  i32     data_offset      (+8 applied by the reader)
    +0x14  i32     table name offset (unused here)
    +0x18  u16     column_count
    +0x1A  u16     row_length
    +0x1C  u32     row_count
    +0x20  columns[]

A column is 5 bytes::

    u8   flags
    i32  name_offset            (relative to chunk + strings_offset)

except when ``flags == 0``: the writer then emitted four extra bytes, so the
reader must skip 3 and take the 5th byte as the real flags (9 bytes total).
``flags & 0xF0`` is the storage class (0x00 none / 0x10 zero / 0x30 constant
-> the column occupies no bytes in a row) and ``flags & 0x0F`` the type
(0 u8, 1 s8, 2 u16, 3 s16, 4 u32, 5 s32, 6 u64, 7 s64, 8 f32, 9/0xA string,
0xB data blob).

Encryption
----------
The XOR key is CRI's classic LCG keystream, not a static key::

    key = 0x655F
    for each byte: out ^= key & 0xFF; key = (key * 0x4115) & 0xFFFFFFFF

Only the low byte matters, and it cycles with period 64, so it looks like a
64-byte repeating key:
``5f cb a7 b3 af 5b 77 cb ff eb 47 d3 4f 7b 17 e3 ...``.
Encrypted archives carry flag ``0x00000000`` in *every* section header and the
``@UTF`` magic itself is encrypted; a decrypted chunk must start with ``@UTF``.

CRILAYLA payloads
-----------------
An entry whose data starts with ``CRILAYLA`` is a CRI LAYLA blob::

    +0x00 "CRILAYLA"
    +0x08 u32 unpacked_size
    +0x0C u32 packed_size
    +0x10 packed stream (bit-oriented, decompressed backwards)
    ...   prefix: the *first* ``size - 0x10 - packed_size`` bytes verbatim

The decoder below is a straight port of GARbro's ``CpkOpener.OpenEntry``.
"""
from __future__ import annotations

import struct
from pathlib import Path

ENC_SEED = 0x655F
ENC_MUL = 0x4115

STORAGE_NONE = 0x00
STORAGE_ZERO = 0x10
STORAGE_CONST = 0x30
SKIP_STORAGE = (STORAGE_NONE, STORAGE_ZERO, STORAGE_CONST)

TYPE_SIZES = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 8, 7: 8, 8: 4}
TYPE_STRING = 0x0A
TYPE_STRING_ALT = 0x09
TYPE_DATA = 0x0B


def keystream(n: int) -> bytes:
    """CRI UTF/XOR keystream (period 64)."""
    key = ENC_SEED
    out = bytearray(n)
    for i in range(n):
        out[i] = key & 0xFF
        key = (key * ENC_MUL) & 0xFFFFFFFF
    return bytes(out)


KEY64 = keystream(64)


def xor_decrypt(buf: bytes) -> bytes:
    ks = KEY64
    return bytes(b ^ ks[i & 63] for i, b in enumerate(buf))


def crilayla_decompress(blob: bytes) -> bytes | None:
    """Decompress a CRILAYLA blob; returns None if it is not one."""
    if len(blob) < 0x10 or blob[:8] != b"CRILAYLA":
        return None
    unpacked, packed = struct.unpack_from("<II", blob, 8)
    if packed > len(blob) - 0x10:
        return None
    prefix_size = len(blob) - (0x10 + packed)
    stream = blob[0x10:0x10 + packed][::-1]
    out = bytearray(unpacked + prefix_size)
    # MSB-first bit reader
    bitpos = 0
    nbits = len(stream) * 8

    def get_bits(n: int) -> int:
        nonlocal bitpos
        v = 0
        for _ in range(n):
            byte_i = bitpos >> 3
            bit_i = 7 - (bitpos & 7)
            v = (v << 1) | ((stream[byte_i] >> bit_i) & 1 if byte_i < len(stream) else 0)
            bitpos += 1
        return v

    sizes = (2, 3, 5, 8)
    dst = prefix_size
    total = len(out)
    while dst < total:
        if get_bits(1) == 0:
            out[dst] = get_bits(8)
            dst += 1
            continue
        count = 3
        offset = get_bits(13) + 3
        rank = 0
        while True:
            bits = sizes[rank]
            step = get_bits(bits)
            count += step
            if rank < 3:
                rank += 1
            if step != (1 << bits) - 1:
                break
        src = dst - offset
        for _ in range(count):
            out[dst] = out[src]
            dst += 1
            src += 1
            if dst >= total:
                break
    # the decompressed body is stored backwards
    body = out[prefix_size:][::-1]
    out[prefix_size:] = body
    out[:prefix_size] = blob[0x10 + packed:0x10 + packed + prefix_size]
    return bytes(out)


class UtfTable:
    def __init__(self, chunk: bytes, decrypt: bool = False):
        if decrypt or chunk[:4] != b"@UTF":
            chunk = xor_decrypt(chunk)
        if chunk[:4] != b"@UTF":
            raise ValueError("not a UTF chunk")
        self.chunk = chunk
        (self.length,) = struct.unpack_from(">I", chunk, 4)
        rows_off, strs_off, data_off = struct.unpack_from(">iii", chunk, 8)
        self.rows_off = rows_off + 8
        self.strs_off = strs_off + 8
        self.data_off = data_off + 8
        ncols, rowlen = struct.unpack_from(">HH", chunk, 0x18)
        (nrows,) = struct.unpack_from(">I", chunk, 0x1C)
        self.ncols, self.rowlen, self.nrows = ncols, rowlen, nrows

        pos = 0x20
        self.columns: list[tuple[int, str, int]] = []
        for _ in range(ncols):
            flags = chunk[pos]
            pos += 1
            if flags == 0:
                pos += 3
                flags = chunk[pos]
                pos += 1
            (noff,) = struct.unpack_from(">i", chunk, pos)
            pos += 4
            self.columns.append((flags, self.string(noff), noff))

        self.rows: list[dict] = []
        base = self.rows_off
        for r in range(nrows):
            p = base + r * rowlen
            row: dict = {}
            for flags, name, _ in self.columns:
                storage = flags & 0xF0
                if storage in SKIP_STORAGE:
                    continue
                typ = flags & 0x0F
                if typ in TYPE_SIZES:
                    n = TYPE_SIZES[typ]
                    raw = chunk[p:p + n]
                    p += n
                    row[name] = int.from_bytes(raw, "big", signed=typ in (1, 3, 5, 7))
                elif typ == 8:
                    (row[name],) = struct.unpack_from(">f", chunk, p)
                    p += 4
                elif typ in (TYPE_STRING, TYPE_STRING_ALT):
                    (off,) = struct.unpack_from(">i", chunk, p)
                    p += 4
                    row[name] = self.string(off)
                elif typ == TYPE_DATA:
                    off, ln = struct.unpack_from(">ii", chunk, p)
                    p += 8
                    row[name] = chunk[self.data_off + off:self.data_off + off + ln]
                else:
                    raise ValueError(f"UTF column type {typ:#x} ({name})")
            self.rows.append(row)

    def string(self, off: int) -> str:
        start = self.strs_off + off
        end = self.chunk.find(b"\0", start)
        if end < 0:
            end = len(self.chunk)
        return self.chunk[start:end].decode("utf-8", "replace")


class Cpk:
    """Random-access reader for the CRI CPK archives used by RNE."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.data = self.path.read_bytes()
        self.sections: dict[str, tuple[int, int, int]] = {}
        pos, flag, size = self._read_section(0)
        self.sections["CPK"] = (pos, flag, size)
        self.toc = UtfTable(self._chunk_at(pos + 16, size), decrypt=(flag == 0))
        self.header = self.toc.rows[0] if self.toc.rows else {}
        self.entries: list[dict] = []
        self._read_entry_table()

    # ---------------------------------------------------------- sections ----
    def _read_section(self, pos: int) -> tuple[int, int, int]:
        magic = self.data[pos:pos + 4]
        if magic not in (b"CPK ", b"TOC ", b"ITOC", b"ETOC"):
            raise ValueError(f"{self.path}: bad section magic {magic!r} at {pos:#x}")
        flag, size = struct.unpack_from(">IQ", self.data, pos + 4)
        name = magic.decode("ascii").strip()
        if name != "CPK":
            self.sections[name] = (pos, flag, size)
        return pos, flag, size

    def _chunk_at(self, off: int, size: int) -> bytes:
        return self.data[off:off + size]

    def section_chunk(self, name: str) -> tuple[bytes, int]:
        pos, flag, size = self.sections[name]
        chunk = self.data[pos + 16:pos + 16 + size]
        return chunk, flag

    # -------------------------------------------------------------- index ----
    def _read_entry_table(self) -> None:
        hdr = self.header
        toc_off = hdr.get("TocOffset")
        content_off = hdr.get("ContentOffset")
        itoc_off = hdr.get("ItocOffset")
        align = hdr.get("Align", 0) or 0
        self.content_offset = content_off or 0
        self.align = align

        if toc_off is None:
            return
        # "TOC " section header sits at TocOffset
        pos = toc_off
        flag, size = struct.unpack_from(">IQ", self.data, pos + 4)
        chunk = self.data[pos + 16:pos + 16 + size]
        table = UtfTable(chunk, decrypt=(flag == 0))
        base_offset = min(content_off or 0, toc_off)
        by_id: dict[int, dict] = {}
        for row in table.rows:
            fid = row.get("ID")
            foff = row.get("FileOffset")
            size_ = row.get("FileSize", 0)
            ex = row.get("ExtractSize")
            if ex is None:
                ex = size_
            name = row.get("FileName", "")
            dirn = row.get("DirName", "")
            if dirn:
                name = dirn.rstrip("/\\") + "/" + name
            if foff is not None:
                foff = foff + base_offset
            by_id[fid] = {
                "id": fid, "name": name, "size": size_, "extract_size": ex,
                "offset": foff, "crc": row.get("CRC"),
            }

        if itoc_off is not None and self.data[itoc_off:itoc_off + 4] == b"ITOC":
            flag, size = struct.unpack_from(">IQ", self.data, itoc_off + 4)
            ichunk = self.data[itoc_off + 16:itoc_off + 16 + size]
            itoc = UtfTable(ichunk, decrypt=(flag == 0 and ichunk[:4] != b"@UTF"))
            irow = itoc.rows[0] if itoc.rows else {}
            rows = []
            if isinstance(irow.get("DataL"), (bytes, bytearray)):
                for key in ("DataL", "DataH"):
                    blob = irow.get(key)
                    if isinstance(blob, (bytes, bytearray)) and blob[:4] == b"@UTF":
                        rows.extend(UtfTable(bytes(blob)).rows)
            if rows:
                for r in rows:
                    e = by_id.get(r.get("ID"))
                    if e is None:
                        continue
                    e["size"] = r.get("FileSize", e["size"])
                    e["extract_size"] = r.get("ExtractSize", e["size"])
                cur = content_off or 0
                for fid in sorted(by_id):
                    e = by_id[fid]
                    e["offset"] = cur
                    cur += e["size"]
                    if align:
                        tail = e["size"] % align
                        if tail:
                            cur += align - tail
        self.entries = [by_id[k] for k in sorted(by_id) if by_id[k]["name"]]

    # ------------------------------------------------------------- access ----
    def read(self, e: dict) -> bytes:
        off = e["offset"]
        size = e.get("size") or 0
        blob = self.data[off:off + size]
        ex = e.get("extract_size") or size
        if size != ex or off is None:
            dec = crilayla_decompress(blob)
            if dec is not None:
                return dec
        if blob[:8] == b"CRILAYLA":
            return crilayla_decompress(blob) or blob
        return blob


if __name__ == "__main__":
    import sys

    for p in sys.argv[1:]:
        cpk = Cpk(p)
        print(f"== {p}")
        print("   sections:", {k: hex(v[0]) for k, v in cpk.sections.items()})
        print("   header keys:", sorted(cpk.header))
        for k in ("TocOffset", "ContentOffset", "ItocOffset", "EtocOffset", "Align"):
            print(f"   {k} = {cpk.header.get(k)}")
        print("   entries:", len(cpk.entries))
        for e in cpk.entries[:12]:
            print("   ", e["id"], e["name"], e["size"], e["extract_size"], hex(e["offset"] or 0))
