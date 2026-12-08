#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""105 Kana Imouto: inventory the ISC (`SM2MPX10`) entries and their text.

Read-only.  The shipped record already carries one `part` per `.ISF`, but the
names are bare script codes (`ED1`, `EV21`, ...), so the book has no structure.
This probe prints, per entry: archive order, byte size, line count, the first
and last readable line, and every line that looks like an in-script chapter /
day marker — the raw material for the tree rebuild.

Usage: python build_kana_probe.py [--markers] [--file EV21]
"""
from __future__ import annotations

import io
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from engine_misc_ikura import decrypt_isf, find_secret, text_lines  # noqa: E402
from extract_light_kana import ROOT, clean, mpx_entries  # noqa: E402

MARKER = re.compile(
    r"^(第[一二三四五六七八九十百0-9]{1,3}[天日夜週回章話]|其の[一二三四五六七八九十]"
    r"|[0-9]{1,2}月[0-9]{1,2}日|\*|\【|■|◆|－|─{3,}|…{3,}$)"
)


def entries() -> list[dict]:
    exe = (ROOT / "KANACHS.EXE").read_bytes()
    secret = find_secret(exe)
    data = (ROOT / "ISC").read_bytes()
    out = []
    for name, off, size in mpx_entries(data):
        if not name.upper().endswith(".ISF"):
            continue
        body = decrypt_isf(data[off:off + size], secret)
        lines = [(v, clean(t)) for v, t in text_lines(body)]
        lines = [(v, t) for v, t in lines if t]
        out.append({"name": Path(name).stem, "raw": name, "bytes": size,
                    "lines": lines})
    return out


def main(argv: list[str]) -> int:
    got = entries()
    print(f"entries={len(got)} lines={sum(len(e['lines']) for e in got)}")
    only = None
    for i, a in enumerate(argv):
        if a == "--file":
            only = argv[i + 1].upper()
    for n, e in enumerate(got, 1):
        first = e["lines"][0][1][:34] if e["lines"] else ""
        last = e["lines"][-1][1][:34] if e["lines"] else ""
        chars = sum(len(t) for _v, t in e["lines"])
        print(f"{n:3d} {e['name']:<8} {e['bytes']:>7}B {len(e['lines']):>5}行 "
              f"{chars:>7}字 | {first} … {last}")
        if "--markers" in argv or (only and e["name"].upper() == only):
            for k, (v, t) in enumerate(e["lines"]):
                if MARKER.match(t) or (len(t) <= 14 and not t.startswith("「")):
                    print(f"      [{k:4d}] {t[:60]}")
    return 0


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    raise SystemExit(main(sys.argv))
