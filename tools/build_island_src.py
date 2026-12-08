#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Decrypt ISLAND's Japanese `scene.int` and dump the CST string table.

CatSystem2 KIF archives from Frontwing here keep a readable entry table but
Blowfish-encrypt each payload with a key derived from the u32 at 8+0x44.
Decrypting the *Japanese* archive matters because it is the same 499 entries as
`cnscene.int`, but its strings are cp932 and its command lines (`0x30`) carry the
script's own `call`/`goto` targets — the only local evidence of scene order.

    python build_island_src.py list           # names + sizes
    python build_island_src.py types          # string-type census over all entries
    python build_island_src.py dump 0 40      # strings of entry #0 (first 40)
    python build_island_src.py cmds           # every distinct 0x30 command head
Read-only.
"""
from __future__ import annotations

import collections
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from engine_misc_cs2_kif import Blowfish, MT19937CatSystem, cst_body, cst_strings, kif_entries  # noqa: E402

BASE = Path(r"F:\Galgame\_extract\025-Island\ISLAND")
ARCHIVE = BASE / "scene.int"


def loader():
    raw = ARCHIVE.read_bytes()
    entries = kif_entries(raw)
    seed = int.from_bytes(raw[8 + 0x44:8 + 0x48], "little")
    bf = Blowfish((MT19937CatSystem(seed).rand()).to_bytes(4, "little"))
    return raw, entries, bf, seed


def bodies(raw, entries, bf):
    for i, (name, off, size) in enumerate(entries):
        if off + size > len(raw) or size < 16:
            continue
        body = cst_body(bf.dec_bytes(raw[off:off + size]))
        if body:
            yield i, name, body


def main() -> int:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "types"
    raw, entries, bf, seed = loader()
    print(f"entries={len(entries)} seed={seed:#x}", file=sys.stderr)

    if cmd == "list":
        for i, (name, off, size) in enumerate(entries):
            print(f"{i:3d} {name:24s} {size:6d}")
        return 0

    if cmd == "types":
        kinds = collections.Counter()
        ok = 0
        for i, name, body in bodies(raw, entries, bf):
            ok += 1
            kinds.update(k for k, _ in cst_strings(body))
            if i == 0:
                print("== entry 0 strings:")
                for k, s in cst_strings(body)[:24]:
                    print(f"  {k:#04x} {s[:80]!r}")
        print(f"decrypted={ok}/{len(entries)}  types={dict(sorted(kinds.items()))}")
        return 0

    if cmd == "dump":
        want = int(sys.argv[2])
        n = int(sys.argv[3]) if len(sys.argv) > 3 else 40
        for i, name, body in bodies(raw, entries, bf):
            if i != want:
                continue
            print(f"== [{i}] {name}")
            for k, s in cst_strings(body)[:n]:
                txt = s.decode("cp932", "replace")
                print(f"  {k:#04x} {txt[:90]!r}")
            break
        return 0

    if cmd == "cmds":
        heads = collections.Counter()
        samples = {}
        for i, name, body in bodies(raw, entries, bf):
            for k, s in cst_strings(body):
                if k != 0x30:
                    continue
                txt = s.decode("cp932", "replace")
                head = re.match(r"[^\s=]+", txt)
                key = head.group(0) if head else txt[:8]
                heads[key] += 1
                samples.setdefault(key, (i, name, txt[:100]))
        for key, n in heads.most_common(60):
            print(f"{n:6d}  {key:28s} {samples[key]}")
        return 0

    print("unknown command", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
