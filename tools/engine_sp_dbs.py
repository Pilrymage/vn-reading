#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""SiglusEngine `.dbs` database decoder (Summer Pockets 091, and any Siglus title).

Container, verified byte-by-byte against this install (37/37 files) and matching
the reference implementation
`marcussacana/SiglusSceneManager -> SiglusSceneManager/DBS.cs`:

  1. `[u32 Magic=1][u32 cLen][u32 dLen]` header, then Siglus LZSS payload.
     Before decompressing, every dword **from dword index 1 on** is XORed with
     `0x89F4622D` (reference: `XOR(ref Script, Begin: 1)` with the default key).
     A 4-byte repeating key `2D 62 F4 89` applied from byte 4 is the same thing.
     `cLen == file_size - 4` for all 37 files -- that is the handle that pins the
     key without any reference code.
  2. LZSS: flag byte per up-to-8 tokens, bit set -> 1 literal byte,
     else 16-bit token: `offset = tok >> 4`, `length = (tok & 0xF) + 2`,
     copying from the output buffer itself.
  3. Second XOR layer (`Decrypt` in the reference): plaintext dword =
     `buf_dword ^ K1` or `buf_dword ^ K2`, chosen per 64-byte block and per
     dword lane by `XORTBL`.  K1 = 0x7190C70E, K2 = 0x499BF135 -- both show up
     as the two dominant dwords of the raw LZSS output.
  4. Result = `Database` struct (7 x u32):
       0 StringEnd, 1..3 unknown, 4 ValueTypeList, 5 ValueList, 6 StringTable
     `ValueTypeList` is an array of `(u32 id, u32 type)`; `type == 0x53` marks a
     string column.  `ValueList` holds u32 offsets into `StringTable`, cycling
     through the column list.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

K1 = 0x7190C70E
K2 = 0x499BF135
XOR_KEY_DWORD = 0x89F4622D
XORTBL = bytes([
    0xFF, 0x00, 0x00, 0xFF, 0xFF, 0x00, 0x00, 0xFF, 0xFF, 0x00,
    0xFF, 0xFF, 0xFF, 0x00, 0xFF, 0x00, 0x00, 0xFF, 0x00, 0x00,
    0x00, 0x00, 0x00, 0xFF, 0xFF,
])


class DbsError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
def undo_header_xor(raw: bytes) -> bytes:
    """XOR every dword from index 1 on with 0x89F4622D."""
    buf = bytearray(raw)
    key = struct.pack("<I", XOR_KEY_DWORD)
    ndw = len(buf) // 4
    for i in range(1, ndw):
        p = i * 4
        for b in range(4):
            buf[p + b] ^= key[b]
    return bytes(buf)


def lzss_unpack(buf: bytes) -> bytes:
    """`[u32 magic][u32 cLen][u32 dLen]` + Siglus LZSS payload."""
    if len(buf) < 12:
        raise DbsError("dbs: shorter than the 12-byte header")
    magic, clen, dlen = struct.unpack_from("<III", buf, 0)
    if magic != 1:
        raise DbsError(f"dbs: bad magic {magic:#x}")
    out = bytearray()
    if dlen == 0:                      # stored / "fake compress"
        return buf[12:]
    pos = 12
    end = len(buf)
    while pos < end and len(out) < dlen:
        flags = buf[pos]
        pos += 1
        for _ in range(8):
            if pos >= end or len(out) >= dlen:
                break
            if flags & 1:
                out.append(buf[pos])
                pos += 1
            else:
                if pos + 2 > end:
                    pos = end
                    break
                b0 = buf[pos]
                b1 = buf[pos + 1]
                pos += 2
                off = (b0 >> 4) | (b1 << 4)
                ln = (b0 & 0xF) + 2
                if off == 0 or off > len(out):
                    raise DbsError(f"dbs: bad backref off={off} out={len(out)}")
                si = len(out) - off
                for _ in range(ln):
                    if len(out) >= dlen:
                        break
                    out.append(out[si])
                    si += 1
            flags >>= 1
    if len(out) != dlen:
        raise DbsError(f"dbs: size mismatch got={len(out)} want={dlen}")
    return bytes(out)


def decrypt_layer(data: bytes) -> bytes:
    """Second XOR layer: per-64-byte block, per-dword lane, K1 or K2."""
    n = len(data)
    ndw = n // 4
    out = bytearray(data)
    k1 = struct.pack("<I", K1)
    k2 = struct.pack("<I", K2)
    # step 1 -- everything XOR K2
    for i in range(ndw):
        p = i * 4
        for b in range(4):
            out[p + b] ^= k2[b]
    # step 2 -- selected lanes switch to K1, reading the *untouched* dword
    for blk in range(n // 64):
        base = blk * 64
        a = blk % 5
        for y in range(16):
            if XORTBL[a * 5 + (y % 5)] != 0xFF:
                continue
            p = base + y * 4
            for b in range(4):
                out[p + b] = data[p + b] ^ k1[b]
    return bytes(out)


def decode(path: str | Path) -> bytes:
    raw = Path(path).read_bytes()
    return decrypt_layer(lzss_unpack(undo_header_xor(raw)))


# ---------------------------------------------------------------------------
@dataclass
class DbsHeader:
    raw: list[int]

    def __getattr__(self, item):
        idx = _HDR.get(item)
        if idx is None:
            raise AttributeError(item)
        return self.raw[idx]


_HDR = {n: i for i, n in enumerate([
    "string_end", "unk1", "unk2", "unk3",
    "value_type_list", "value_list", "string_table",
])}


def parse_header(data: bytes) -> DbsHeader:
    if len(data) < 28:
        raise DbsError("dbs: payload shorter than the 28-byte Database header")
    return DbsHeader([struct.unpack_from("<i", data, i * 4)[0] for i in range(7)])


def column_types(data: bytes, h: DbsHeader) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    if not (0 < h.value_type_list < len(data)):
        return out
    p = h.value_type_list
    while p + 8 <= len(data) and p < h.value_list:
        tid, typ = struct.unpack_from("<II", data, p)
        out.append((tid, typ))
        p += 8
        if len(out) > 4096:
            break
    return out


def _read_cstr(data: bytes, p: int) -> str:
    e = data.find(b"\x00", p)
    if e < 0:
        e = len(data)
    return data[p:e].decode("cp932", "replace")


def _read_ucstr(data: bytes, p: int) -> str:
    end = p
    while end + 1 < len(data) and data[end:end + 2] != b"\x00\x00":
        end += 2
    return data[p:end].decode("utf-16le", "replace")


def values(data: bytes, h: DbsHeader, codec: str = "utf-16le") -> list[object]:
    """Walk the value list; string columns resolve to their text."""
    cols = column_types(data, h)
    is_str = [typ == 0x53 for _, typ in cols]
    if not is_str:
        raise DbsError("dbs: no string columns declared")
    out: list[object] = []
    p = h.value_list
    dfid = 0
    end = min(h.string_table, len(data))
    while p + 4 <= end:
        v = struct.unpack_from("<I", data, p)[0]
        p += 4
        if is_str[dfid]:
            sp = h.string_table + v
            if codec == "utf-16le":
                out.append(_read_ucstr(data, sp))
            elif codec == "cp932":
                out.append(_read_cstr(data, sp))
            else:
                out.append(data[sp:data.find(b"\x00", sp)].decode(codec, "replace"))
        else:
            out.append(v)
        dfid += 1
        if dfid >= len(is_str):
            dfid = 0
    return out


def detect_codec(data: bytes, h: DbsHeader) -> str:
    """Reference `DiscoveryEncoding`: consecutive 0x00 bytes => UTF-16."""
    start, stop = h.string_table, h.string_end
    if not (0 <= start < stop <= len(data)):
        return "cp932"
    blown = 0
    i = start
    while i < stop - 1:
        if data[i] == 0 and data[i + 1] == 0:
            blown += 1
        i += 1
    return "utf-16le" if blown > 0 else "cp932"


def strings_of(path: str | Path) -> tuple[list[str], dict]:
    data = decode(path)
    h = parse_header(data)
    codec = detect_codec(data, h)
    try:
        vals = values(data, h, codec)
    except DbsError:
        vals = []
    return [v for v in vals if isinstance(v, str)], {
        "size": len(data), "codec": codec,
        "value_type_list": h.value_type_list,
        "value_list": h.value_list,
        "string_table": h.string_table,
        "string_end": h.string_end,
        "columns": len(column_types(data, h)),
        "values": len(vals),
    }


if __name__ == "__main__":
    import sys
    for f in sys.argv[1:]:
        ss, info = strings_of(f)
        print(f"=== {Path(f).name} {info}")
        for s in ss[:12]:
            print("   ", repr(s))
