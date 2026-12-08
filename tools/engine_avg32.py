#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""AVG32 (`PACL` + `PACK` + LZ) reader, for Kanon's Chinese `DAT\\SEEN.TXT`.

The container and the LZ are taken from `siglus_rs/crates/avg32/src/archive.rs`
(the same author as `xp3-brute`), not guessed:

    PACL header 0x20; entry 0x20 = name[16] + offset + packed_size + unpacked_size
    packed_size == unpacked_size -> stored raw
    otherwise payload = "PACK" + u32 + unpacked_size(u32) + packed_size(u32) + LZ

Text inside the script payload is null-terminated CP932/GBK, introduced by the
`0xfe`/`0xff` text opcodes (`formatted_text` in `scenario.rs` reads them the same
way). A full VM is out of scope here, so `iter_strings` walks every C string and
`looks_like_prose` drops the identifiers, font names and file paths that the
script also stores in the same shape.
"""
from __future__ import annotations

import struct
from pathlib import Path

HEADER = 0x20
ENTRY = 0x20


class PaclArchive:
    def __init__(self, data: bytes) -> None:
        if data[:4] != b"PACL":
            raise ValueError("not a PACL archive")
        self.data = data
        count = struct.unpack_from("<I", data, 0x10)[0]
        self.entries: list[tuple[str, int, int, int]] = []
        for i in range(count):
            at = HEADER + i * ENTRY
            name = data[at:at + 16].split(b"\0")[0].decode("ascii", "replace")
            off, packed, unpacked, _ = struct.unpack_from("<IIII", data, at + 16)
            self.entries.append((name, off, packed, unpacked))

    @classmethod
    def open(cls, path: str | Path) -> "PaclArchive":
        return cls(Path(path).read_bytes())

    def read_entry(self, idx: int) -> bytes:
        _name, off, packed, unpacked = self.entries[idx]
        blob = self.data[off:off + packed]
        if packed == unpacked:
            return blob
        if blob[:4] != b"PACK":
            raise ValueError(f"entry {idx}: missing PACK header")
        declared_unpacked = struct.unpack_from("<I", blob, 8)[0]
        declared_packed = struct.unpack_from("<I", blob, 12)[0]
        if declared_unpacked != unpacked or declared_packed != len(blob):
            raise ValueError(
                f"entry {idx}: PACK sizes disagree "
                f"({declared_unpacked}/{declared_packed} vs {unpacked}/{len(blob)})"
            )
        return unpack_lz(blob[0x10:], declared_unpacked)

    def names(self) -> list[str]:
        return [e[0] for e in self.entries]


def unpack_lz(src: bytes, out_len: int) -> bytes:
    """AVG32's MSB-first LZ: flags byte, then 8 tokens, high bit = literal."""
    out = bytearray()
    i = 0
    n = len(src)
    while len(out) < out_len:
        if i >= n:
            break
        flags = src[i]
        i += 1
        for bit in range(8):
            if len(out) >= out_len:
                break
            if flags & (0x80 >> bit):
                if i >= n:
                    return bytes(out)
                out.append(src[i])
                i += 1
                continue
            if i + 1 >= n:
                return bytes(out)
            token = src[i] | (src[i + 1] << 8)
            i += 2
            count = (token & 0x0F) + 2
            distance = (token >> 4) + 1
            if distance > len(out):
                return bytes(out)
            for _ in range(count):
                if len(out) >= out_len:
                    break
                out.append(out[len(out) - distance])
    return bytes(out)


def iter_strings(payload: bytes) -> list[tuple[int, bytes]]:
    """Every null-terminated run that could be text, in file order."""
    out = []
    cur = bytearray()
    start = 0
    for i, b in enumerate(payload):
        if b == 0:
            if len(cur) >= 2:
                out.append((start, bytes(cur)))
            cur = bytearray()
        else:
            if not cur:
                start = i
            cur.append(b)
    return out


JUNK_HINTS = (".g00", ".pdt", ".wav", ".ogg", ".bmp", ".pck", ".ini", "\\", "/", "_.", "_")


def looks_like_prose(raw: bytes, min_len: int = 4) -> bool:
    if len(raw) < min_len:
        return False
    try:
        s = raw.decode("cp932")
    except UnicodeDecodeError:
        try:
            s = raw.decode("gbk")
        except UnicodeDecodeError:
            return False
    if any(h.lower() in s.lower() for h in JUNK_HINTS):
        return False
    cjk = sum(1 for c in s if "\u4e00" <= c <= "\u9fff" or "\u3040" <= c <= "\u30ff")
    return cjk / max(len(s), 1) >= 0.3
