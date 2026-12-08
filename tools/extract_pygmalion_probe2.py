#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""076 MPK: verify the XOR-0x58 name table and recover the index layout."""
from __future__ import annotations

import re
import struct
import sys
from pathlib import Path

GAME = Path(r"F:\Galgame\_extract\076-Pygmalion of Overlapping Shadows\愿望的碎片与白银契约者")
OUT = Path(r"D:\github\vn-reading\tools\_pyg_probe2.txt")


def names_from(raw: bytes, mask: int = 0x58):
    """Yield (pos, decoded) for every plausible '\\name.ext' after unmasking."""
    out = []
    body = bytes(b ^ mask for b in raw)
    for m in re.finditer(rb"\\[0-9A-Za-z_\\ .\-]{2,60}\.[A-Za-z0-9]{1,4}", body):
        out.append((m.start(), m.group().decode("latin-1")))
    return out


def main() -> None:
    lines: list[str] = []
    say = lines.append
    for name in ("Scenario.mpk", "cm.mpk", "System.mpk"):
        raw = (GAME / name).read_bytes()
        say(f"\n===== {name} size={len(raw)}")
        # tail 8 KiB is where the table looks like it lives
        tail = raw[-8192:]
        base = len(raw) - len(tail)
        hits = names_from(tail)
        say(f"  unmasked name hits in tail: {len(hits)}")
        for pos, s in hits[:40]:
            say(f"    +{base+pos:#x}  {s}")
        # stride between consecutive hits
        poss = [p for p, _ in hits]
        diffs = sorted({b - a for a, b in zip(poss, poss[1:])})
        say(f"  distinct stride values (first 12): {diffs[:12]}")

    # ---- Chinese text hunt in the localisation exe ----
    for exe in ("Agreement_chs.exe", "Agreement.exe", "SFS_AGREEMENT.exe"):
        p = GAME / exe
        if not p.exists():
            continue
        raw = p.read_bytes()
        say(f"\n===== {exe} size={len(raw)}")
        for enc, pat in (("gbk", rb"(?:[\xb0-\xf7][\xa1-\xfe]){4,}"),
                         ("utf16le", rb"(?:[\x00-\xff][\x4e-\x9f]){4,}"),
                         ("sjis", rb"(?:[\x81-\x9f\xe0-\xef][\x40-\xfc]){4,}")):
            hits = re.findall(pat, raw)
            sample = []
            for h in hits[:6]:
                try:
                    sample.append(h.decode(enc))
                except Exception:
                    pass
            say(f"  {enc}: {len(hits)} runs  sample={sample}")

    OUT.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
