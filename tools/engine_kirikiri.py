#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Read KiriKiri `data.xp3` archives and pull out the script text.

XP3 layout
----------
    u8[11]  signature  "XP3\\r\\n \\n\\x1a\\x8b\\x67\\x01"
    u64     index offset
    then at that offset the index of entries, each stored as

        u8[4] "File"  u64 size  <packed chunk list>
            chunk "info"  u32 flags, u64 orig size, u64 arc size, u16 name len,
                          UTF-16LE name
            chunk "segm"  segment descriptors (offset/size pairs)
            chunk "adlr"  Adler-32 checksum

Segments are usually raw; `type` bit 0x80000000 marks a zlib stream.

Scripts are TLG-adjacent `.ks` text files (KiriKiri Script), stored as CP932 or
UTF-16LE depending on the build. Only the ones carrying text are extracted.
"""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

SIG = b"XP3\r\n \n\x1a\x8b\x67\x01"


def _u64(buf: bytes, off: int) -> int:
    return struct.unpack_from("<Q", buf, off)[0]


def read_index(raw: bytes) -> list[dict]:
    if raw[:11] != SIG:
        raise ValueError("not an XP3 archive")
    idx_off = _u64(raw, 11)
    entries = []
    pos = idx_off
    while pos < len(raw):
        if raw[pos : pos + 4] != b"File":
            break
        size = _u64(raw, pos + 4)
        end = pos + 12 + size
        body = raw[pos + 12 : end]
        info = _parse_chunks(body)
        if info:
            entries.append(info)
        pos = end
        # entries may be 8-byte aligned
        while pos < len(raw) and pos % 8 and raw[pos : pos + 4] != b"File":
            pos += 1
    return entries


def probe(path: Path) -> dict:
    """Describe an XP3 archive without extracting it.

    Many commercial Steam builds ship an XP3 whose index is encrypted: the
    header is valid but no `File`/`info`/`segm` chunk can be found. Reporting
    that plainly is more useful than an empty extraction.
    """
    raw = path.read_bytes()
    if raw[:11] != SIG:
        return {"ok": False, "reason": "not an XP3 signature"}
    has_file = b"File" in raw
    has_info = b"info" in raw
    has_segm = b"segm" in raw
    enc = not (has_file and has_info and has_segm)
    entries = [] if enc else read_index(raw)
    scripts = [e["name"] for e in entries if e["name"].lower().endswith(SCRIPT_EXT)]
    return {
        "ok": not enc,
        "encrypted": enc,
        "size_mib": round(len(raw) / 1024**2, 1),
        "entries": len(entries),
        "scripts": len(scripts),
        "reason": "index is encrypted or non-standard" if enc else "readable",
    }


def _parse_chunks(body: bytes) -> dict | None:
    pos = 0
    name = ""
    segs: list[tuple[int, int, bool]] = []
    orig = 0
    while pos + 12 <= len(body):
        tag = body[pos : pos + 4]
        length = _u64(body, pos + 4)
        data = body[pos + 12 : pos + 12 + length]
        if tag == b"info":
            flags = struct.unpack_from("<I", data, 0)[0]
            orig = _u64(data, 4)
            name_len = struct.unpack_from("<H", data, 16)[0]
            name = data[18 : 18 + name_len].decode("utf-16-le", "replace").rstrip("\x00")
        elif tag == b"segm":
            for i in range(0, len(data), 28):
                if i + 28 > len(data):
                    break
                _flags, off, sz, _csz = struct.unpack_from("<IQQQ", data, i)
                segs.append((off, sz, bool(_flags & 0x80000000)))
        pos += 12 + length
    if not name:
        return None
    return {"name": name, "size": orig, "segments": segs}


def read_entry(raw: bytes, entry: dict) -> bytes:
    out = bytearray()
    for off, size, packed in entry["segments"]:
        blob = raw[off : off + size]
        if packed:
            try:
                blob = zlib.decompress(blob)
            except zlib.error:
                pass
        out.extend(blob)
    return bytes(out)


SCRIPT_EXT = (".ks", ".tjs", ".csv")


def iter_scripts(path: Path):
    """Yield (name, bytes) for every text-bearing entry in the archive."""
    raw = path.read_bytes()
    for entry in read_index(raw):
        low = entry["name"].lower()
        if low.endswith(SCRIPT_EXT):
            yield entry["name"], read_entry(raw, entry)


def decode_script(blob: bytes) -> str:
    """KiriKiri stores scripts as UTF-16LE with BOM or plain CP932."""
    if blob[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return blob.decode("utf-16", "replace")
    if len(blob) > 4 and blob[1:2] == b"\x00" and blob[3:4] == b"\x00":
        return blob.decode("utf-16-le", "replace")
    for enc in ("cp932", "gbk", "utf-8"):
        try:
            return blob.decode(enc)
        except UnicodeDecodeError:
            continue
    return blob.decode("cp932", "replace")


if __name__ == "__main__":
    import sys

    p = Path(sys.argv[1])
    raw = p.read_bytes()
    entries = read_index(raw)
    print(f"{p.name}: {len(entries)} entries")
    by_ext: dict[str, int] = {}
    for e in entries:
        ext = Path(e["name"]).suffix.lower() or "(none)"
        by_ext[ext] = by_ext.get(ext, 0) + 1
    for ext, n in sorted(by_ext.items(), key=lambda kv: -kv[1])[:12]:
        print(f"   {ext:<10} {n}")
    ks = [e for e in entries if e["name"].lower().endswith(".ks")][:3]
    for e in ks:
        text = decode_script(read_entry(raw, e))
        print(f"\n--- {e['name']} ({len(text)} chars) ---")
        print(text[:400])
