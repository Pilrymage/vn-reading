#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Where are the common-route menus? (106-Yume Miru Kusuri)

A walkthrough lists common-route options such as 「提醒她」「不給她食物」, but the
record only has the one 3-option menu in M004_02A. Two hypotheses:

  H1 the options are in the payload but not as one `１．…２．…` run, so the
     splitter never fired;
  H2 the options are not in this archive at all (they live in another file).

This prints every CJK run that contains any full-width digit, plus a direct
search for the walkthrough's wording, so H1 vs H2 is decided by bytes.
"""
from __future__ import annotations

import io
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_ruf as R  # noqa: E402

RIO = Path(r"F:\Galgame\_extract\106-Yume Miru Kusuri\梦见之药\rio.arc")
DIGIT = re.compile(r"[０-９1-9]")
PROBE_WORDS = ["提醒她", "認命", "不給她食物", "買麵包", "屋頂上吃", "陪安東妮特", "離開她"]


def main() -> int:
    data = RIO.read_bytes()
    entries, _ = R.read_index(data)
    print("== full-width-digit runs (any position) ==")
    n = 0
    for name, size, off in entries:
        if name in R.SYSTEM_SCRIPTS:
            continue
        blob = R.unrot(data[off:off + size])
        for pos, run in R.split_runs(blob):
            s = R.decode_content(run)
            if s is None:
                continue
            if DIGIT.search(s) and ("．" in s or "、" in s or "\n" in s or "。" in s):
                n += 1
                if n <= 60:
                    print(f"  {name:<10} @{pos:6d} {s[:120]!r}")
    print("  total candidate runs:", n)

    print("\n== direct search for walkthrough wording ==")
    for w in PROBE_WORDS:
        hits = []
        for name, size, off in entries:
            if name in R.SYSTEM_SCRIPTS:
                continue
            blob = R.unrot(data[off:off + size])
            try:
                idx = blob.decode("cp950", "ignore").find(w)
            except Exception:
                idx = -1
            if idx >= 0:
                hits.append(name)
        print(f"  {w!r}: {hits[:6]}{' ...' if len(hits) > 6 else ''}  ({len(hits)})")

    print("\n== context of the one known menu (M004_02A @7215) ==")
    for name, size, off in entries:
        if name == "M004_02A":
            blob = R.unrot(data[off:off + size])
            print("  raw  :", blob[7180:7290].hex())
            print("  ascii:", repr(blob[7180:7290]))
            break
    return 0


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    raise SystemExit(main())
