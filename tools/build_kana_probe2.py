#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""105 Kana Imouto: recover the reading order from the `.ISF` call graph.

The `ISC` archive is stored **alphabetically** (ED1..ED6, EV00..EV4A, LOAD,
MAIN, ...), so archive order is not reading order — the shipped flat record
therefore opens on an ending script.  This probe decrypts every `.ISF`, walks
its command stream, and collects every ASCII token that names another entry
(`EV21`, `ED4`, ...).  Those references are the only in-container evidence for
what follows what.

Usage: python build_kana_probe2.py [--op 0x2A] [--dump EV21]
"""
from __future__ import annotations

import io
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from engine_misc_ikura import commands, decrypt_isf, find_secret  # noqa: E402
from extract_light_kana import ROOT, mpx_entries  # noqa: E402

TOKEN = re.compile(rb"[A-Z][A-Z0-9_]{1,11}")


def load() -> dict[str, list[tuple[int, bytes]]]:
    secret = find_secret((ROOT / "KANACHS.EXE").read_bytes())
    data = (ROOT / "ISC").read_bytes()
    out: dict[str, list[tuple[int, bytes]]] = {}
    for name, off, size in mpx_entries(data):
        if not name.upper().endswith(".ISF"):
            continue
        body = decrypt_isf(data[off:off + size], secret)
        out[Path(name).stem.upper()] = commands(body)
    return out


def main(argv: list[str]) -> int:
    scripts = load()
    names = set(scripts)
    dump = None
    for i, a in enumerate(argv):
        if a == "--dump":
            dump = argv[i + 1].upper()
    print(f"scripts={len(scripts)}")
    ops = Counter()
    for nm, cmds in scripts.items():
        for op, _p in cmds:
            ops[op] += 1
    print("opcode histogram (top 24):",
          " ".join(f"{op:#04x}:{n}" for op, n in ops.most_common(24)))

    refs: dict[str, list[str]] = {}
    targets_of: dict[str, Counter] = {}
    for nm, cmds in scripts.items():
        found: list[str] = []
        for op, pay in cmds:
            for m in TOKEN.finditer(pay):
                t = m.group(0).decode("ascii")
                if t in names and t != nm:
                    found.append(f"{t}@{op:#04x}")
        refs[nm] = found
        c: Counter = Counter()
        for f in found:
            c[f] += 1
        targets_of[nm] = c
    print("\n-- cross-script references --")
    inbound: Counter = Counter()
    for nm in sorted(scripts):
        if refs[nm]:
            print(f"  {nm:<8} -> {' '.join(refs[nm][:14])}")
        for f in refs[nm]:
            inbound[f.split("@")[0]] += 1
    print("\n-- inbound count (how many scripts name it) --")
    for nm, n in inbound.most_common(40):
        print(f"  {nm:<8} {n}")

    if dump:
        print(f"\n-- opcode/token stream of {dump} --")
        for op, pay in scripts[dump]:
            toks = [m.group(0).decode("ascii") for m in TOKEN.finditer(pay)]
            if toks:
                print(f"  {op:#04x} {toks}")
    return 0


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    raise SystemExit(main(sys.argv))
