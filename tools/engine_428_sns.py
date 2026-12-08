#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""428 `sns` script container: header + embedded files.

Transcribed from `snuk182/ShibuyaTools` (`SnsHeader.cs`, `SnsFile.cs`):

    string(16) zero1 | i32 dummy1 | i32 zero2 | i32 dummy2
    string(12) zero3 | i32 offset1 | i32 offset2
    string(0x30) zero4 | i32 offset3
    string(12) zero5 | i32 offset4
    string(12) zero6 | string(0x50) zero7 | i32 dummy3
    string(12) zero8 | string(0x20) name
    SnsFile[] files            i32 count, then { i32 offset, i32 size }

`offset1..4` are absolute positions of trailing sections (an offset table and
two payload tails); the embedded files start right after the header.
"""
from __future__ import annotations

import struct
from pathlib import Path

import engine_428_wad as W


class SnsReader:
    def __init__(self, data: bytes) -> None:
        self.d = data
        self.p = 0

    def raw(self, n: int) -> bytes:
        v = self.d[self.p : self.p + n]
        self.p += n
        return v

    def i32(self) -> int:
        v = struct.unpack_from("<i", self.d, self.p)[0]
        self.p += 4
        return v

    def fixed(self, n: int) -> str:
        return self.raw(n).decode("ascii", "replace").rstrip("\x00")


def read_sns(data: bytes) -> dict:
    r = SnsReader(data)
    h = {}
    h["zero1"] = r.fixed(16)
    h["dummy1"] = r.i32()
    h["zero2"] = r.i32()
    h["dummy2"] = r.i32()
    h["zero3"] = r.fixed(12)
    h["offset1"] = r.i32()
    h["offset2"] = r.i32()
    h["zero4"] = r.fixed(0x30)
    h["offset3"] = r.i32()
    h["zero5"] = r.fixed(12)
    h["offset4"] = r.i32()
    h["zero6"] = r.fixed(12)
    h["zero7"] = r.fixed(0x50)
    h["dummy3"] = r.i32()
    h["zero8"] = r.fixed(12)
    h["name"] = r.fixed(0x20)
    count = r.i32()
    files = []
    for _ in range(count):
        off = r.i32()
        size = r.i32()
        files.append({"off": off, "size": size})
    h["files"] = files
    h["first_file_offset"] = r.p
    return h


def main() -> int:
    files, data_offset = W.read_wad(W.NEW)
    ent = next(f for f in files if f["name"] == "script/to.sns64")
    raw = bytearray(W.read_file(W.NEW, data_offset, ent))
    dec = bytes(W.sns_decode(raw))
    print(f"payload {len(dec):,} bytes")
    h = read_sns(dec)
    for k, v in h.items():
        if k == "files":
            print(f"   files = {len(v)}")
        else:
            print(f"   {k} = {v!r}")
    print()
    for i, f in enumerate(h["files"][:8]):
        name = dec[f["off"] : f["off"] + 0x30].split(b"\x00", 1)[0].decode("ascii", "replace")
        ok = f["off"] + f["size"] <= len(dec)
        print(f"   [{i}] off={f['off']:>10,} size={f['size']:>10,} in_range={ok} name={name!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
