#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""428 `AGAR` WAD reader and `sns` script decoder.

Transcribed from `snuk182/ShibuyaTools` (`WadHeader.cs`, `WadFile.cs`,
`WadEntry.cs`, `WadDirectory.cs`, `SnsHeader.cs`, `SnsEncoder.cs`). Every
hand-derived guess failed for one reason: the two integers in a `WadFile` are
stored **with their high bit set**, and the real value is recovered by masking
it off:

    Size   = RawSize   & 0x7FFFFFFFFFFFFFFF
    Offset = RawOffset & 0x7FFFFFFFFFFFFFFF

Read naively, a `size` of 21 comes back as 0x8000000000000015 and a `offset` of
5 comes back as 0x8000000000000005 — which is exactly the "impossible" numbers
that stalled every earlier attempt.

    WadHeader
        "AGAR" | i32 major | i32 minor
        prefixed bytes   extra
        WadFile[]        i32 count, then { prefixed name, i64 raw_size, i64 raw_offset }
        WadDirectory[]   i32 count, then { prefixed name, i32 count,
                                          { prefixed name, u8 type } }

Payload of a file sits at `data_offset + Offset`, where `data_offset` is the
position right after the header.

Scripts (`.sns` / `.sns64`) are masked by adding a fixed 16-byte key byte-wise:

    CSD-CSCNV:01.82\\0

Decoding subtracts it. One fixed key for every payload, so this is a constant
transform rather than the per-file stream cipher an earlier round assumed.
"""
from __future__ import annotations

import struct
from pathlib import Path

BASE = Path(r"F:\Galgame\_extract\050-428 Shibuya Scramble\428_shibuya_scramble_en")
NEW = BASE / "shibuya_desktop_data_core.wad"
OLD = BASE / "shibuya_desktop_data_core.wad.OrigBAK"

SNS_KEY = b"CSD-CSCNV:01.82\x00"
MASK = 0x7FFFFFFFFFFFFFFF


def sns_decode(buf: bytearray) -> bytearray:
    n = len(SNS_KEY)
    for i in range(len(buf)):
        buf[i] = (buf[i] - SNS_KEY[i % n]) & 0xFF
    return buf


def sns_encode(buf: bytearray) -> bytearray:
    n = len(SNS_KEY)
    for i in range(len(buf)):
        buf[i] = (buf[i] + SNS_KEY[i % n]) & 0xFF
    return buf


class Reader:
    def __init__(self, fh) -> None:
        self.fh = fh

    def i32(self) -> int:
        return struct.unpack("<i", self.fh.read(4))[0]

    def i64(self) -> int:
        return struct.unpack("<q", self.fh.read(8))[0]

    def u8(self) -> int:
        return self.fh.read(1)[0]

    def magic(self, want: bytes) -> None:
        got = self.fh.read(len(want))
        if got != want:
            raise ValueError(f"bad magic {got!r}, wanted {want!r}")

    def prefixed(self) -> bytes:
        n = self.i32()
        if not (0 <= n <= (1 << 20)):
            raise ValueError(f"implausible prefix length {n} at {self.fh.tell() - 4:#x}")
        return self.fh.read(n)

    def prefixed_str(self) -> str:
        return self.prefixed().decode("ascii", "replace")


def read_wad(path: Path) -> tuple[list[dict], int]:
    """Return (files with names, data offset)."""
    size = path.stat().st_size
    with path.open("rb") as fh:
        r = Reader(fh)
        r.magic(b"AGAR")
        r.i32()                                 # major
        r.i32()                                 # minor
        r.prefixed()                            # extra
        nfiles = r.i32()
        if not (0 < nfiles < (1 << 20)):
            raise ValueError(f"implausible file count {nfiles}")
        files = []
        for _ in range(nfiles):
            name = r.prefixed_str()
            raw_size = r.i64()
            raw_off = r.i64()
            files.append({"name": name, "size": raw_size & MASK, "off": raw_off & MASK})
        ndirs = r.i32()
        if not (0 <= ndirs < (1 << 20)):
            raise ValueError(f"implausible dir count {ndirs}")
        for _ in range(ndirs):
            r.prefixed_str()
            nent = r.i32()
            for _ in range(nent):
                r.prefixed_str()
                r.u8()
        data_offset = fh.tell()
    bad = [f for f in files if f["off"] + f["size"] > size]
    if bad:
        raise ValueError(f"{len(bad)}/{len(files)} past EOF, first={bad[0]}")
    return files, data_offset


def read_file(path: Path, data_offset: int, entry: dict) -> bytes:
    with path.open("rb") as fh:
        fh.seek(data_offset + entry["off"])
        return fh.read(entry["size"])


def main() -> int:
    for label, p in (("old", OLD), ("new", NEW)):
        if not p.exists():
            print(f"{label}: missing")
            continue
        try:
            files, data_offset = read_wad(p)
        except Exception as exc:  # noqa: BLE001
            print(f"{label}: FAILED {type(exc).__name__}: {exc}")
            continue
        print(f"\n=== {label}  {p.name}  {p.stat().st_size:,} files={len(files)}  data@{data_offset:#x}")
        for f in files[:4]:
            print(f"   {f['name'][:44]:<46} off={f['off']:>12,} size={f['size']:>12,}")
        scripts = [f for f in files if f["name"].lower().endswith((".sns", ".sns64"))]
        print(f"   --- scripts: {len(scripts)}")
        for f in scripts:
            print(f"   {f['name'][:44]:<46} off={f['off']:>12,} size={f['size']:>12,}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
