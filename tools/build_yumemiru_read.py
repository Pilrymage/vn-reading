#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Print head/tail of chosen WSC scripts.

  python build_yumemiru_read.py T001_13 --n 400
  python build_yumemiru_read.py T001_12K --tail 20
  python build_yumemiru_read.py N003_15A N003_15B --n 15 --tail 15
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_ruf as R  # noqa: E402

RIO = Path(r"F:\Galgame\_extract\106-Yume Miru Kusuri\梦见之药\rio.arc")


def load() -> dict[str, list[dict]]:
    data = RIO.read_bytes()
    entries, _ = R.read_index(data)
    out = {}
    for name, size, off in entries:
        if name in R.SYSTEM_SCRIPTS:
            continue
        out[name] = R.parse_script(R.unrot(data[off:off + size]))[0]
    return out


def main(argv: list[str]) -> int:
    n = 25
    tail = 0
    if "--n" in argv:
        n = int(argv[argv.index("--n") + 1])
    if "--tail" in argv:
        tail = int(argv[argv.index("--tail") + 1])
    names = [a for a in argv[1:] if not a.startswith("--") and not a.isdigit()]
    scripts = load()
    for nm in names:
        if nm not in scripts:
            print(f"!! no such script: {nm}")
            continue
        recs = scripts[nm]
        chars = sum(len(r["text"]) for r in recs)
        print(f"\n=== {nm}  {len(recs)} recs / {chars} chars ===")
        body = recs if tail == 0 else recs
        if tail:
            print(f"--- head {n}")
            for r in recs[:n]:
                who = f"<{r['speaker']}> " if r["speaker"] else ""
                print(f"  {r['kind'][:4]:<5} {who}{r['text'][:90]}")
            print(f"--- tail {tail}")
            for r in recs[-tail:]:
                who = f"<{r['speaker']}> " if r["speaker"] else ""
                print(f"  {r['kind'][:4]:<5} {who}{r['text'][:90]}")
        else:
            for k, r in enumerate(recs[:n]):
                who = f"<{r['speaker']}> " if r["speaker"] else ""
                print(f"  [{k:3d}] {r['kind'][:4]:<5} {who}{r['text'][:90]}")
            if len(recs) > n:
                print(f"  ... {len(recs) - n} more")
    return 0


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    raise SystemExit(main(sys.argv))
