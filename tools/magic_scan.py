#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Tally the real magic numbers of every extracted file, by extension.

Engine identification by publisher is unreliable (`.int` here is not LiveMaker,
`.dat` spans three unrelated formats), so this reports what the bytes actually
say. Output feeds the extraction backlog.
"""
from __future__ import annotations

import json
import struct
import sys
from collections import Counter, defaultdict
from pathlib import Path

EXTRACT = Path("F:/Galgame/_extract")

# magic -> likely format, matched on the first bytes
KNOWN = {
    b"KIF\x00": "KiriKiri KIF archive",
    b"XP3\r": "KiriKiri XP3",
    b"ARCVE": "Nitro+ PK2",
    b"RPA-": "Ren'Py RPA",
    b"\x89PNG": "PNG image",
    b"RIFF": "RIFF (wav/avi)",
    b"OGG": "Ogg audio",
    b"PK\x03\x04": "ZIP",
    b"MZ": "Windows EXE",
    b"BM": "BMP image",
    b"\xff\xd8\xff": "JPEG",
    b"TLG0": "KiriKiri TLG image",
    b"NS2": "NScripter NSA",
    b"OggS": "Ogg",
    b"ID3": "MP3",
    b"#!": "script shebang",
}


def guess(head: bytes) -> str:
    for magic, name in KNOWN.items():
        if head.startswith(magic):
            return name
    if head[:2] in (b"\x78\x9c", b"\x78\x01", b"\x78\xda"):
        return "zlib stream"
    return "unknown"


def main() -> int:
    roots = sorted(p for p in EXTRACT.iterdir() if p.is_dir())
    if len(sys.argv) > 1:
        want = set(sys.argv[1:])
        roots = [r for r in roots if r.name in want or r.name.split("-")[0] in want]
    rows = []
    for root in roots:
        per = defaultdict(Counter)
        samples: dict[str, str] = {}
        for f in root.rglob("*"):
            if not f.is_file():
                continue
            ext = f.suffix.lower() or "(none)"
            try:
                with f.open("rb") as fh:
                    head = fh.read(16)
            except OSError:
                continue
            kind = guess(head)
            per[ext][kind] += 1
            if kind not in samples:
                samples[kind] = f"{f.relative_to(root)}  {head[:8].hex()}"
        rows.append({"root": root.name, "by_ext": {e: dict(c) for e, c in per.items()}, "samples": samples})
        print(f"=== {root.name}")
        for ext, c in sorted(per.items(), key=lambda kv: -sum(kv[1].values()))[:6]:
            print(f"   {ext:<10} {dict(c)}")
            for kind in c:
                if kind in samples and samples[kind].split("  ")[0].lower().endswith(ext):
                    print(f"      例: {samples[kind][:90]}")
    Path(__file__).resolve().parent.parent.joinpath("data", "magic_report.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
