#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Print head/tail of chosen FLOWERS scripts (by entry name), with speakers."""
from __future__ import annotations

import io
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_iga import IgaArchive  # noqa: E402
from engine_iga_script import scan_script  # noqa: E402

IGA = Path(r"F:\Galgame\_extract\034-Flowers\FLOWERS 秋篇\script.iga")
NAME_MARK = "＃"


def main(argv: list[str]) -> int:
    n = 8
    tail = 8
    if "--n" in argv:
        n = int(argv[argv.index("--n") + 1])
    if "--tail" in argv:
        tail = int(argv[argv.index("--tail") + 1])
    want = [a for a in argv[1:] if not a.startswith("--") and not a.isdigit()]
    arc = IgaArchive(IGA)
    by_name = {e["name"]: e for e in arc.entries}
    for w in want:
        e = by_name.get(w)
        if e is None:
            print(f"!! no entry {w}")
            continue
        texts = scan_script(bytes(c ^ 0xFF for c in arc.read(e)))
        spk = Counter(t[1:].strip() for t in texts if t.startswith(NAME_MARK))
        print(f"\n=== {w}  frag={len(texts)} chars={sum(len(t) for t in texts)}")
        print("   speakers:", spk.most_common(6))
        print("   --- head")
        for t in texts[:n]:
            print("     ", t[:88])
        print("   --- tail")
        for t in texts[-tail:]:
            print("     ", t[:88])
    return 0


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    raise SystemExit(main(sys.argv))
