#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Look for chapter headings / scene markers inside the decrypted .s scripts."""
from __future__ import annotations

import io
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_iga import IgaArchive  # noqa: E402
from engine_iga_script import scan_script  # noqa: E402

IGA = Path(r"F:\Galgame\_extract\034-Flowers\FLOWERS 秋篇\script.iga")
PAT = re.compile(r"(第.{1,3}章|プロローグ|エピローグ|終章|序章|幕間|間章|chapter)", re.I)


def main() -> int:
    arc = IgaArchive(IGA)
    for e in arc.entries:
        name = e["name"]
        raw = bytes(c ^ 0xFF for c in arc.read(e))
        for t in scan_script(raw):
            if PAT.search(t):
                print(f"{name:<16} {t[:90]!r}")
    return 0


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    raise SystemExit(main())
