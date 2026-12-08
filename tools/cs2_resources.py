#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Read CatSystem2's V_CODE resources out of a PE file.

CatSystem2 stores its archive key material as PE version resources:

    V_CODE   obfuscated bytes, XOR'd with 0xCD
    V_CODE2  the TocSeed source; hashed to derive the per-index file-name key

`KEY_CODE` (also a resource) is the Blowfish key used to decrypt `V_CODE`, whose
result in turn decrypts `__key__.dat` in each `.int` archive.

This module only *locates and extracts* those resources; the crypto lives in
`engine_cs2.py`.
"""
from __future__ import annotations

import struct
from pathlib import Path

RT_VERSION = 16


def _u16(b: bytes, o: int) -> int:
    return struct.unpack_from("<H", b, o)[0]


def _u32(b: bytes, o: int) -> int:
    return struct.unpack_from("<I", b, o)[0]


def sections(raw: bytes) -> list[dict]:
    if raw[:2] != b"MZ":
        return []
    pe = _u32(raw, 0x3C)
    if raw[pe : pe + 4] != b"PE\x00\x00":
        return []
    nsec = _u16(raw, pe + 6)
    opt = pe + 24
    sec_table = opt + _u16(raw, pe + 20)
    out = []
    for i in range(nsec):
        off = sec_table + i * 40
        name = raw[off : off + 8].rstrip(b"\x00").decode("latin-1")
        vsize = _u32(raw, off + 8)
        vaddr = _u32(raw, off + 12)
        rsize = _u32(raw, off + 16)
        raddr = _u32(raw, off + 20)
        out.append(
            {"name": name, "vaddr": vaddr, "vsize": vsize, "raddr": raddr, "rsize": rsize}
        )
    return out


def rva_to_off(secs: list[dict], rva: int) -> int:
    for s in secs:
        if s["vaddr"] <= rva < s["vaddr"] + max(s["vsize"], s["rsize"]):
            return s["raddr"] + (rva - s["vaddr"])
    return -1


def iter_resources(raw: bytes) -> list[tuple[int, str, bytes]]:
    """(type, name, data) for each top-level resource."""
    secs = sections(raw)
    if not secs:
        return []
    pe = _u32(raw, 0x3C)
    # data directory entry 2 = resource table
    opt = pe + 24
    # PE32: optional header standard fields are 96 bytes with 32-bit ImageBase;
    # PE32+ (0x20b) is the same 96 bytes here, the +16 is only in the loader
    # fields that follow the data directories.
    magic = _u16(raw, opt)
    dd = opt + (96 if magic == 0x10B else 112)
    res_rva, res_size = _u32(raw, dd + 2 * 8), _u32(raw, dd + 2 * 8 + 4)
    if not res_rva:
        return []
    base = rva_to_off(secs, res_rva)
    out: list[dict] = []

    def walk(dir_off: int, path: list, depth: int) -> None:
        if depth > 3:
            return
        named = _u16(raw, dir_off + 12)
        ident = _u16(raw, dir_off + 14)
        for i in range(named + ident):
            ent = dir_off + 16 + i * 8
            name_id = _u32(raw, ent)
            child = _u32(raw, ent + 4)
            if child & 0x80000000:
                label = ""
                if name_id & 0x80000000:
                    str_off = base + (name_id & 0x7FFFFFFF)
                    ln = _u16(raw, str_off)
                    label = raw[str_off + 2 : str_off + 2 + ln * 2].decode("utf-16-le", "replace")
                walk(base + (child & 0x7FFFFFFF), path + [label or name_id], depth + 1)
                continue
            data_ent = base + child
            data_rva = _u32(raw, data_ent)
            data_size = _u32(raw, data_ent + 4)
            off = rva_to_off(secs, data_rva)
            if off < 0 or data_size > 1 << 20:
                continue
            name = ""
            if name_id & 0x80000000:
                # string name: u16 length then UTF-16
                str_off = base + (name_id & 0x7FFFFFFF)
                ln = _u16(raw, str_off)
                name = raw[str_off + 2 : str_off + 2 + ln * 2].decode("utf-16-le", "replace")
            # `path` holds the enclosing type/id chain; the leaf name is
            # `name` when the last entry was a string, else the numeric id.
            # `path` is the chain of enclosing names; CatSystem2 stores its
            # key material under custom resource *types* named KEY_CODE /
            # V_CODE / V_CODE2, whose leaves are called KEY or DATA.
            type_name = path[0] if path else ""
            leaf = name or str(name_id)
            out.append(
                {
                    "type_id": path[1] if len(path) > 1 else 0,
                    "type_name": type_name,
                    "name": leaf,
                    "data": raw[off : off + data_size],
                }
            )

    walk(base, [], 0)
    return out


def find_codes(exe: Path) -> dict[str, bytes]:
    """Return {'V_CODE': bytes, 'V_CODE2': bytes, 'KEY_CODE': bytes} if present."""
    raw = exe.read_bytes()
    found: dict[str, bytes] = {}
    for rtype, rname, data in iter_resources(raw):
        low = rname.lower()
        # These come through as plain resource names in practice
        if low in ("v_code", "v_code2", "key_code", "v_code1"):
            found[low.upper() if "_" in low else low] = data
    if found:
        return {k.replace("V_CODE", "V_CODE"): v for k, v in found.items()}
    # fallback: many builds keep them as RT_VERSION blobs named V_CODE*
    for rtype, rname, data in iter_resources(raw):
        if rname.upper().startswith(("V_CODE", "KEY_CODE")):
            found[rname.upper()] = data
    return found


if __name__ == "__main__":
    import sys

    for arg in sys.argv[1:]:
        p = Path(arg)
        codes = find_codes(p)
        print(f"{p.name}: {[k for k in codes]}")
        for k, v in codes.items():
            print(f"   {k}: {len(v)}B  {v[:16].hex()}")
