#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Find every plausible *script* (not media) file in the unpacked games, so a
format hunt starts from "where is the text probably already plaintext".

Reported per game: plaintext script candidates, archive candidates, and any
Chinese-patch directory, because a patch usually ships .txt/.sc/.ks unmodified.
"""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(r"F:\Galgame\_extract")

SCRIPT_EXT = {
    ".txt", ".sc", ".scn", ".ks", ".tjs", ".nss", ".nps", ".ngs", ".gsc", ".ips",
    ".cst", ".ast", ".rpy", ".lua", ".sli", ".dat", ".lib", ".bcs", ".msk", ".s",
    ".in", ".adv", ".asd", ".snr", ".ws2", ".ybn", ".vn", ".mjo", ".tseq",
}
ARCHIVE_EXT = {
    ".xp3", ".nsa", ".npa", ".pak", ".pk2", ".pfs", ".mpk", ".cpz", ".paz",
    ".xfl", ".g00", ".arc", ".war", ".iso", ".mdf", ".cdi", ".bin", ".wad",
    ".ypf", ".iga", ".pac", ".rpa", ".afs", ".int", ".cpk", ".arc",
}
PATCH_HINT = re.compile(r"汉化|漢化|补丁|補丁|chinese|_chs|_cn|cn_|zh|中文", re.I)


def scan(base: Path) -> dict:
    ext_count: dict[str, int] = defaultdict(int)
    ext_bytes: dict[str, int] = defaultdict(int)
    samples: dict[str, list[str]] = defaultdict(list)
    patch_dirs: list[str] = []
    for p in base.rglob("*"):
        if p.is_dir():
            if PATCH_HINT.search(p.name):
                patch_dirs.append(str(p.relative_to(base))[:60])
            continue
        try:
            size = p.stat().st_size
        except OSError:
            continue
        ext = p.suffix.lower()
        ext_count[ext] += 1
        ext_bytes[ext] += size
        if ext in SCRIPT_EXT and len(samples[ext]) < 2:
            samples[ext].append(f"{p.relative_to(base)}({size//1024}K)")
    return {
        "script": {k: (ext_count[k], ext_bytes[k], samples[k]) for k in sorted(ext_count) if k in SCRIPT_EXT},
        "archive": {k: (ext_count[k], ext_bytes[k]) for k in sorted(ext_count) if k in ARCHIVE_EXT},
        "patch": patch_dirs[:4],
    }


def main() -> int:
    import sys

    want = sys.argv[1:]
    for base in sorted(ROOT.iterdir()):
        if not base.is_dir():
            continue
        if want and not any(base.name.startswith(w) for w in want):
            continue
        r = scan(base)
        print(f"=== {base.name}")
        if r["patch"]:
            print(f"    汉化/补丁目录: {r['patch']}")
        for ext, (n, b, s) in r["script"].items():
            print(f"    S {ext:<8} x{n:<6} {b/1048576:>8.1f}M  {'; '.join(s)}")
        for ext, (n, b) in r["archive"].items():
            print(f"    A {ext:<8} x{n:<6} {b/1048576:>8.1f}M")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
