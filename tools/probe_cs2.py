#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Triage CatSystem2 `.int` archives: is the KIF index encrypted?

Documented layout (TriggersTools.CatSystem2 wiki):
    "KIF\\0" + u32 entry_count
    entry: 64-byte Shift-JIS name (obfuscated) + u32 offset + u32 length
A `__key__.dat` entry means the archive is encrypted: its length field is the
MT19937 seed that derives the Blowfish key, and every offset/length was
Blowfish-decrypted in 8-byte blocks.

Unencrypted archives can be read directly; encrypted ones need the game's
V_CODE2 resource, so this tool reports which is which before any work starts.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

NAME = 64
ENTRY = NAME + 8


def probe(path: Path) -> dict:
    with path.open("rb") as fh:
        head = fh.read(8)
        if head[:4] != b"KIF\x00":
            return {"file": path.name, "ok": False, "reason": "not KIF"}
        count = struct.unpack_from("<I", head, 4)[0]
        if count == 0 or count > 500_000:
            return {"file": path.name, "ok": False, "reason": f"bad count {count}"}
        blob = fh.read(count * ENTRY)
    names = []
    encrypted = False
    for i in range(min(count, 400)):
        raw = blob[i * ENTRY : i * ENTRY + NAME]
        name = raw.split(b"\x00", 1)[0].decode("cp932", "replace")
        names.append(name)
        if name.strip().lower() == "__key__.dat":
            encrypted = True
    cst = [n for n in names if n.lower().endswith(".cst")]
    return {
        "file": path.name,
        "ok": True,
        "count": count,
        "encrypted": encrypted,
        "cst": len(cst),
        "sample": names[:4],
        "cst_sample": cst[:3],
    }


if __name__ == "__main__":
    roots = [Path(a) for a in sys.argv[1:]] or [Path("F:/Galgame/_extract")]
    for root in roots:
        for p in sorted(root.rglob("*.int")):
            info = probe(p)
            if info.get("ok"):
                flag = "加密" if info["encrypted"] else "明文"
                print(
                    f'  {flag}  {p.name:<18} 条目{info["count"]:>6} '
                    f'cst={info["cst"]:<4} {info["sample"][:2]}'
                )
            else:
                print(f'  skip  {p.name:<18} {info.get("reason")}')
