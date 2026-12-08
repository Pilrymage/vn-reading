#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Narcissu 3rd: list the `.mjo` entries and dump the *menu* scripts' strings.

`098-Narcissu.json` only holds the 82 scenario scripts (those with >=3 text
lines).  The remaining `.mjo` in `update.arc` are menus, and the story-select
menu is the one place where the package names its own episodes — which is what
a 幕/章 structure has to be built on.  This probe prints every entry name and,
for the non-scenario ones, all `0x840` strings that look like a title.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine_misc_majiro import Mjo, disassemble, read_arc  # noqa: E402

BASE = Path(r"F:\Galgame\_extract\098-Narcissu\Narcissu 3rd")

# the 82 families the shipped record already contains
SCENARIO_PREFIX = ("nar", "hime", "product")


def decode_cn(raw: bytes) -> str:
    from extract_misc import _decode_cn  # noqa: PLC0415

    return _decode_cn(raw)


def script_strings(blob: bytes, e) -> list[str]:
    s = Mjo(blob[e.offset:e.offset + e.size])
    s.decrypt()
    out = []
    for ins in disassemble(s.bytecode()):
        if ins.op == 0x840 and ins.raw:
            out.append(decode_cn(ins.raw))
    return out


def all_strings(blob: bytes, e) -> list[tuple[int, str]]:
    """Every string operand, whatever the opcode — menu call lists live here."""
    s = Mjo(blob[e.offset:e.offset + e.size])
    s.decrypt()
    out = []
    for ins in disassemble(s.bytecode()):
        if ins.raw:
            out.append((ins.op, decode_cn(ins.raw)))
    return out


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    show_all = "--all" in sys.argv
    arc = args[0] if args else "update.arc"
    blob = (BASE / arc).read_bytes()
    entries = read_arc(blob)
    print(f"{arc}: {len(entries)} entries")
    scen, menu = [], []
    for e in entries:
        stem = Path(e.name).stem
        (scen if stem.startswith(SCENARIO_PREFIX) else menu).append(e)
    print(f"  scenario-ish {len(scen)}, other {len(menu)}")
    if show_all:
        print("--- every .mjo ---")
        for e in entries:
            if e.name.lower().endswith(".mjo"):
                try:
                    n = len(script_strings(blob, e))
                except Exception as ex:  # noqa: BLE001
                    n = f"!! {ex}"
                print(f"  {e.name:22} {e.size:7}  lines={n}")
        return 0
    print("--- other .mjo ---")
    for e in menu:
        if not e.name.lower().endswith(".mjo"):
            continue
        try:
            pairs = all_strings(blob, e)
        except Exception as ex:  # noqa: BLE001
            print(f"  {e.name}  !! {ex}")
            continue
        print(f"  {e.name}  ({len(pairs)} strings)")
        for op, s in pairs[:60]:
            print(f"      {op:#06x}  {s[:70]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
