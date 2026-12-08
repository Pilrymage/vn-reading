#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Read the story-select menu out of Narcissu 3rd's *Japanese* script archive.

`update.arc` is the Chinese patch; the menus (`menu.mjo`, `title.mjo`) stay in
`scenario.arc`, cp932.  The story-select list is the only place where the package
states the running order of its episodes, so it settles the 集/幕 order without
guessing from the file names.

Both decodings are printed: the patch mixes cp932 punctuation into GBK text, so
seeing cp932 and GBK side by side is how a string is read correctly.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine_misc_majiro import Mjo, disassemble, read_arc  # noqa: E402

BASE = Path(r"F:\Galgame\_extract\098-Narcissu\Narcissu 3rd")


def s982(raw: bytes) -> str:
    try:
        return raw.decode("cp932")
    except UnicodeDecodeError:
        return raw.decode("cp932", "replace")


def strings_of(blob: bytes, e) -> list[tuple[int, str]]:
    s = Mjo(blob[e.offset:e.offset + e.size])
    s.decrypt()
    return [(ins.op, s982(ins.raw)) for ins in disassemble(s.bytecode()) if ins.raw]


def main() -> int:
    arc = sys.argv[1] if len(sys.argv) > 1 else "scenario.arc"
    want = sys.argv[2] if len(sys.argv) > 2 else ""
    blob = (BASE / arc).read_bytes()
    entries = read_arc(blob)
    print(f"{arc}: {len(entries)} entries")
    for e in entries:
        if not e.name.lower().endswith(".mjo"):
            continue
        if want and want.lower() not in e.name.lower():
            continue
        try:
            pairs = strings_of(blob, e)
        except Exception as ex:  # noqa: BLE001
            print(f"  {e.name}  !! {ex}")
            continue
        if not pairs:
            continue
        print(f"  {e.name}  ({len(pairs)} strings)")
        for op, s in pairs:
            print(f"      {op:#06x}  {s[:70]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
