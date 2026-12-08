#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""061-Ayakashibito / propeller: WAR container reconnaissance.

Prints, for every *.WAR:
  - head 64 bytes hex
  - tail 64 bytes hex
  - a guess at the container type
Also dumps strings from Ayakasi.exe that look like file-name patterns.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

GAME = Path(r"F:\Galgame\_extract\061-Ayakashibito\Future-h")


def hexs(b: bytes) -> str:
    return " ".join(f"{x:02x}" for x in b)


def main() -> None:
    wars = sorted(GAME.glob("*.WAR"))
    print(f"{len(wars)} WAR files")
    groups: dict[str, list[str]] = {}
    for p in wars:
        n = p.stat().st_size
        with open(p, "rb") as fh:
            head = fh.read(64)
            fh.seek(max(0, n - 64))
            tail = fh.read(64)
        magic = head[:8]
        if magic.startswith(b"WARC"):
            kind = "WARC"
        elif head[:4] == b"\x00\x00\x01\xba":
            kind = "MPEG-PS"
        elif head[:4] == b"RIFF":
            kind = "RIFF"
        elif head[:3] == b"Ogg":
            kind = "OGG"
        else:
            kind = "?"
        groups.setdefault(kind, []).append(p.name)
        print(f"\n== {p.name}  size={n} ({n:#x})  kind={kind}")
        print("   head:", hexs(head))
        print("   tail:", hexs(tail))
    print("\n--- groups ---")
    for k, v in groups.items():
        print(k, len(v), v)

    # ---- exe strings ----
    exe = GAME / "Ayakasi.exe"
    raw = exe.read_bytes()
    print(f"\n--- strings from {exe.name} ({len(raw)} bytes) ---")
    for pat in (rb"[ -~]{5,}"):
        pass
    seen = set()
    hits = []
    for m in re.finditer(rb"[\x20-\x7e]{5,}", raw):
        s = m.group().decode("ascii")
        if s in seen:
            continue
        seen.add(s)
        low = s.lower()
        if any(k in low for k in (".war", ".mpk", ".dat", ".ini", "warc", "propeller",
                                 "script", "sound", "voice", "movie", "bgm", "pack")):
            hits.append((m.start(), s))
    for off, s in hits[:400]:
        print(f"  {off:#08x}  {s}")
    print(f"  ({len(hits)} hits)")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
