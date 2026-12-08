#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""FLOWERS 秋篇 (IGA) structure probe: archive entry order and per-entry text.

Read-only. Prints every `.s` entry of script.iga with its text-fragment count,
char count, and head/tail fragments, so the chapter tree can be built from the
archive's own order instead of from the flat record.
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_iga import IgaArchive  # noqa: E402
from engine_iga_script import scan_script  # noqa: E402

IGA = Path(r"F:\Galgame\_extract\034-Flowers\FLOWERS 秋篇\script.iga")


def main(argv: list[str]) -> int:
    arc = IgaArchive(IGA)
    rows = []
    for k, e in enumerate(arc.entries):
        raw = bytes(c ^ 0xFF for c in arc.read(e))
        texts = scan_script(raw)
        chars = sum(len(t) for t in texts)
        rows.append((k, e["name"], len(raw), texts, chars))
    print(f"entries: {len(rows)}")
    tot_t = tot_c = 0
    for k, name, size, texts, chars in rows:
        tot_t += len(texts)
        tot_c += chars
        head = " | ".join(t[:16] for t in texts[:2])
        tail = " | ".join(t[:16] for t in texts[-2:])
        print(f"{k:3d} {name:<26} raw={size:7d} frag={len(texts):5d} chars={chars:6d}  {head}")
        if "--full" in argv:
            print(f"      tail: {tail}")
    print(f"TOTAL frag={tot_t} chars={tot_c}")
    return 0


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    raise SystemExit(main(sys.argv))
