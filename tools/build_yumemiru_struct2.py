#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Structure probe #2 for 106-Yume Miru Kusuri.

Looks for the engine's own *scenario flow* rather than for prose keywords:
  A. ASCII runs that look like script names (`T001_05A`, `A002_13`, ...) inside
     the payload - a jump table would make the branch order explicit;
  B. run-level menu markers (full-width 1-9 or circled digits) so we know
     whether the 3 `choice` records are really the only menus;
  C. the 6 bytes of opcode context before every CJK run, to see which opcodes
     actually delimit narration (41) / speech (42) and what else occurs.

Read-only.
"""
from __future__ import annotations

import io
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_ruf as R  # noqa: E402

RIO = Path(r"F:\Galgame\_extract\106-Yume Miru Kusuri\梦见之药\rio.arc")
SCRIPT_REF = re.compile(rb"^[TANM]\d{3}_\d{2}[A-Z]?$")
MENU_HEAD = re.compile(r"^\s*(?:[１-９][．.、]|[①-⑳]|[（(][１-９][）)]|[１-９]\s)")


def main() -> int:
    data = RIO.read_bytes()
    entries, _ = R.read_index(data)
    scripts = {}
    for name, size, off in entries:
        if name in R.SYSTEM_SCRIPTS:
            continue
        scripts[name] = data[off:off + size]

    print("== A. script-name references inside payloads (jump table?) ==")
    total_refs = 0
    for name in sorted(scripts, key=R.chapter_key):
        blob = R.unrot(scripts[name])
        refs = []
        for pos, run in R.split_runs(blob):
            if SCRIPT_REF.match(run):
                ctx = blob[max(0, pos - 8):pos]
                refs.append((pos, run.decode("ascii", "replace"), ctx.hex()))
        if refs:
            total_refs += len(refs)
            print(f"  {name:<10} {len(refs):3d} refs")
            for pos, ref, ctx in refs[:12]:
                print(f"      @{pos:6d} {ref:<10} ctx={ctx}")
    print("  scripts with refs:", sum(1 for n in scripts if True), "total refs:", total_refs)

    print("\n== A2. any ASCII run >=4 chars that is not a known resource name ==")
    names = {e[0] for e in entries} | set(R.SYSTEM_SCRIPTS)
    weird = Counter()
    for name in scripts:
        blob = R.unrot(scripts[name])
        for pos, run in R.split_runs(blob):
            if 4 <= len(run) <= 12 and all(32 <= b < 127 for b in run):
                s = run.decode("ascii")
                if s not in names and not re.match(r"^(bgm|SE_|BG_|EV\d|TEFMSK|VOICE)", s):
                    weird[s] += 1
    for s, n in weird.most_common(40):
        print(f"   {n:4d}  {s!r}")

    print("\n== B. run-level menu-looking runs ==")
    for name in sorted(scripts, key=R.chapter_key):
        blob = R.unrot(scripts[name])
        for pos, run in R.split_runs(blob):
            try:
                s = run.decode("cp950")
            except UnicodeDecodeError:
                continue
            if MENU_HEAD.match(s):
                print(f"  {name:<10} @{pos:6d} {s[:80]!r}")

    print("\n== C. opcode context before CJK runs (9 bytes) ==")
    ctx_counter = Counter()
    for name in scripts:
        blob = R.unrot(scripts[name])
        for pos, run in R.split_runs(blob):
            if R.decode_content(run) is None:
                continue
            ctx = blob[max(0, pos - 9):pos]
            ctx_counter[ctx.hex()] += 1
    print("  distinct contexts:", len(ctx_counter))
    for ctx, n in ctx_counter.most_common(25):
        ops = [ctx[i:i + 2] for i in range(0, len(ctx), 2)]
        print(f"   {n:5d}  {ctx}  bytes={ops}")
    return 0


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    raise SystemExit(main())
