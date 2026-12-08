#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Inventory of rio.arc: every script, its family / chapter / scene, its text.

Read-only probe. Purpose: decide the part/section tree for
106-Yume Miru Kusuri from the engine's own script names plus the 41/42
opcode stream, instead of guessing from the flat record.

Usage:  python build_yumemiru_inventory.py [--full]
"""
from __future__ import annotations

import io
import json
import struct
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_ruf as R  # noqa: E402

RIO = Path(r"F:\Galgame\_extract\106-Yume Miru Kusuri\梦见之药\rio.arc")


def scene_key(name: str) -> tuple[int, str]:
    return R.chapter_key(name)


def main(argv: list[str]) -> int:
    data = R.read_index and RIO.read_bytes()
    entries, check = R.read_index(data)
    print("check:", check)
    print("entries:", len(entries))

    names = [e[0] for e in entries]
    sysn = [n for n in names if n in R.SYSTEM_SCRIPTS]
    print(f"system scripts: {len(sysn)}")

    fams: dict[str, list[tuple[str, int, int]]] = defaultdict(list)
    odd: list[str] = []
    for name, size, off in entries:
        if name in R.SYSTEM_SCRIPTS:
            continue
        if "_" in name:
            fams[name.split("_")[0]].append((name, size, off))
        else:
            odd.append(name)
    print("families:", {k: len(v) for k, v in fams.items()})
    print("no-underscore:", odd)

    total_chars = 0
    total_recs = 0
    for fam in sorted(fams):
        items = sorted(fams[fam], key=lambda t: scene_key(t[0]))
        print(f"\n=== {fam}  ({len(items)} scripts) ===")
        for name, size, off in items:
            blob = R.unrot(data[off:off + size])
            recs, st = R.parse_script(blob)
            chars = sum(len(r["text"]) for r in recs)
            total_chars += chars
            total_recs += len(recs)
            num, rest = scene_key(name)
            kinds = Counter(r["kind"] for r in recs)
            head = " | ".join(r["text"][:18].replace("\n", " ") for r in recs[:2])
            tail = " | ".join(r["text"][:18].replace("\n", " ") for r in recs[-2:])
            ch = f"ch{num:02d}{rest}"
            print(f"  {name:<10} {ch:<7} sz={size:6d} rec={len(recs):4d} "
                  f"chr={chars:5d} sp={kinds['speech']:4d} nr={kinds['narration']:4d} "
                  f"ch={kinds['choice']}")
            if "--full" in argv:
                print(f"      head: {head}")
                print(f"      tail: {tail}")
    print(f"\nTOTAL recs={total_recs} chars={total_chars}")

    # the record on disk, for cross-check
    rec_path = Path(__file__).resolve().parent.parent / "data" / "nitro_records" / "106-Yume Miru Kusuri.json"
    if rec_path.exists():
        d = json.loads(rec_path.read_text(encoding="utf-8"))
        print("record stats:", d["stats"])
    return 0


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    raise SystemExit(main(sys.argv))
