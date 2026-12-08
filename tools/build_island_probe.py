#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe: recover per-scene identity for 025-Island from the CST string table.

`cnscene.int` entries are Blowfish-encrypted CatScene blobs.  Inside each one
the string table carries `0xF0` script-name strings (the scene's real file
label) right next to its text, so the KIF entry name is not the only handle we
have.  This dumps one row per scene so the route grouping can be read off real
data instead of guessed.

Read-only; prints JSON to stdout (redirect it yourself).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from engine_misc_cs2_kif import (  # noqa: E402
    Blowfish, MT19937CatSystem, cst_body, cst_strings, kif_entries,
)

ARCHIVE = Path(r"F:\Galgame\_extract\025-Island\ISLAND\cnscene.int")
KANA = re.compile(r"[\u3040-\u30ff]")
CTRL = re.compile(r"[\x00-\x08\x0b-\x1f]")


def main() -> int:
    raw = ARCHIVE.read_bytes()
    entries = kif_entries(raw)
    seed = int.from_bytes(raw[8 + 0x44:8 + 0x48], "little")
    bf = Blowfish((MT19937CatSystem(seed).rand()).to_bytes(4, "little"))
    print(f"# entries={len(entries)} seed={seed:#x}", file=sys.stderr)
    rows = []
    scene_no = 0
    for name, off, size in entries:
        if off + size > len(raw) or size < 64:
            continue
        data = bf.dec_bytes(raw[off:off + size])
        body = cst_body(data)
        if not body:
            continue
        strings = cst_strings(body)
        script_names = []
        nmsg = 0
        speakers = {}
        first = ""
        for kind, raw_s in strings:
            if kind == 0xF0:
                script_names.append(raw_s.decode("gbk", "ignore").strip("\x00 "))
                continue
            if kind == 0x21:
                spk = raw_s.decode("gbk", "ignore").strip("\u3000 ")
                speakers[spk] = speakers.get(spk, 0) + 1
                continue
            if kind == 0x20:
                txt = raw_s.decode("gbk", "ignore")
                if not first and not KANA.search(txt):
                    first = txt[:60]
                nmsg += 1
        if not nmsg:
            continue
        scene_no += 1
        rows.append({
            "scene": scene_no,
            "entry": name,
            "bytes": size,
            "scripts": script_names[:6],
            "msg": nmsg,
            "speakers": dict(sorted(speakers.items(), key=lambda kv: -kv[1])[:6]),
            "first": first,
        })
    print(json.dumps(rows, ensure_ascii=False, indent=0))
    print(f"# scenes={len(rows)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
