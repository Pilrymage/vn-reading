#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""038 Adabana: re-read `data.arc` and print the 39 StringMap scenes.

Read-only.  `extract_adabana.py` already labels parts by the obfuscated-name
marker (name[2]) and sections by scene number, so the open questions for a tree
rebuild are: does the marker really split the book into 巻, what opens and
closes each scene, and where does the epilogue start.

Usage: python build_adabana_probe.py [--head N]
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from engine_liarsoft_gsi import classify_language, lzss_decompress, parse_stringmap, read_arc  # noqa: E402
from extract_adabana import GAME, VOLUMES, clean  # noqa: E402


def main(argv: list[str]) -> int:
    head = 3
    for i, a in enumerate(argv):
        if a == "--head":
            head = int(argv[i + 1])
    entries, blob = read_arc(GAME / "data.arc")
    maps = []
    for index, (name, size, decsize, offset) in enumerate(entries):
        raw = lzss_decompress(blob[offset:offset + size], capacity=decsize)
        strings = parse_stringmap(raw)
        if not strings:
            continue
        maps.append(dict(index=index, name=name, lang=classify_language(strings),
                         strings=strings))
    from collections import Counter
    print("map languages:", dict(Counter(m["lang"] for m in maps)))
    fam = Counter(m["name"][:3] for m in maps)
    print("name prefixes:", dict(fam))
    story = [m for m in maps if m["lang"] == "ZH-HANS" and m["name"].startswith("F$")]
    story.sort(key=lambda m: m["index"])
    print(f"story maps={len(story)} entries={len(entries)}")
    for seq, m in enumerate(story, 1):
        vol = VOLUMES.get(m["name"][2] if len(m["name"]) > 2 else "", "?")
        lines = [clean(s) for s in m["strings"]]
        lines = [s for s in lines if s]
        chars = sum(len(s) for s in lines)
        print(f"{seq:3d} idx={m['index']:4d} {m['name'][:2]}..{m['name'][2]!r} "
              f"{len(lines):4d}行 {chars:6d}字 | {vol}")
        for s in lines[:head]:
            print(f"        > {s[:78]}")
        print(f"        … {lines[-1][:78] if lines else ''}")
    return 0


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    raise SystemExit(main(sys.argv))
