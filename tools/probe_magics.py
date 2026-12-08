#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Sample the first bytes of every unresolved container so format work starts
from real evidence instead of a guess from the file extension."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(r"F:\Galgame\_extract")

TARGETS = [
    ("014-YU-NO", "*.arc"),
    ("019-Ever 17", "*.dat"),
    ("019-Ever 17", "*.e17"),
    ("020-Remember 11", "*.afs"),
    ("021-Chaos;Head", "*.rpa"),
    ("022-Chaos;Child", "*.mpk"),
    ("024-Himawari", "*.int"),
    ("025-Island", "*.int"),
    ("026-Hapymaher", "*.cpz"),
    ("026-Hapymaher", "*.ps3"),
    ("029-Totono", "*.npa"),
    ("029-Totono", "*.ngs"),
    ("030-Raging Loop", "*.assets"),
    ("031-Leyline", "*.pac"),
    ("034-Flowers", "*.iga"),
    ("035-Meteor World Actor", "*.pfs"),
    ("036-Robotics;Notes", "*.cpk"),
    ("037-Iwaihime", "*.drt"),
    ("038-Adabana Odd Tales", "*.arc"),
    ("039-Sekien no Inganock", "*.xfl"),
    ("040-Ourai no Gahkthun", "*.gsc"),
    ("042-Cannonball", "*.lim"),
    ("042-Cannonball", "*.msk"),
    ("043-Forest", "*.xfl"),
    ("050-428 Shibuya Scramble", "*.wad"),
    ("057-Dies Irae", "*.lib"),
    ("058-Demonbane", "*.npa"),
    ("061-Ayakashibito", "*.war"),
    ("073-Ne no Kami", "*.pfs"),
    ("076-Pygmalion of Overlapping Shadows", "*.mpk"),
    ("078-Little Busters", "*.g00"),
    ("078-Little Busters", "*.nwa"),
    ("080-Kira Kira", "*.arc"),
    ("083-Kanon", "*.pdt"),
    ("085-Ef A Fairy Tale of the Two", "*.paz"),
    ("086-Eden", "*.paz"),
    ("088-Trinoline", "*.paz"),
    ("090-Nanairo Reincarnation", "*.arc"),
    ("093-Symphonic Rain", "*.pak"),
    ("098-Narcissu", "*.arc"),
    ("099-Majo Koi Nikki", "*.pac"),
    ("099-Majo Koi Nikki", "*.pgd"),
    ("101-Maggot Baits", "*.ypf"),
    ("105-Kana Imouto", "*.suf"),
    ("106-Yume Miru Kusuri", "*.arc"),
]


def main() -> int:
    for d, pat in TARGETS:
        base = ROOT / d
        if not base.exists():
            print(f"{d:<44} MISSING")
            continue
        files = sorted(
            (f for f in base.rglob(pat) if f.is_file()),
            key=lambda f: -f.stat().st_size,
        )[:2]
        if not files:
            print(f"{d:<44} no {pat}")
            continue
        for f in files:
            try:
                head = f.read_bytes()[:40]
            except OSError as exc:
                print(f"{d:<44} {f.name} READ-FAIL {exc}")
                continue
            size = f.stat().st_size
            print(
                f"{d:<44} {f.name[:26]:<27} {size:>12,}  "
                f"{head[:20].hex():<40} {head[:16]!r}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
