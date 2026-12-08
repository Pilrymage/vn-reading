#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""LB2 probe 12: residual-loss audit.

Blindly scan every block for runs that *read as Japanese prose* (>=4 hiragana)
and compare, per block, with what the fixed extractor actually emits.  A block
where the blind scan finds prose but the extractor emits far less is real
remaining loss; a block where both are empty simply holds no prose.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))

from engine_reallive import (  # noqa: E402
    SECOND_XOR, ScenarioParser, _apply_xor2, _scenario_body, read_toc,
)

SEEN = Path(r"F:\Galgame\_extract\078-Little Busters\Little Busters! EX\SEEN.TXT")
KEYS = SECOND_XOR["LBEX"]
OUT = Path(__file__).resolve().parent / "p12_residual.json"


def lead(b: int) -> bool:
    return 0x81 <= b <= 0x9F or 0xE0 <= b <= 0xEF


def trail(b: int) -> bool:
    return 0x40 <= b <= 0x7E or 0x80 <= b <= 0xFC


def prose_runs(buf: bytes, minhira: int = 4) -> list[str]:
    runs: list[str] = []
    cur = bytearray()
    i, n = 0, len(buf)
    while i < n:
        b = buf[i]
        if lead(b) and i + 1 < n and trail(buf[i + 1]):
            cur += buf[i:i + 2]
            i += 2
        elif 0x20 <= b <= 0x7E and b not in (0x22, 0x28, 0x29, 0x7B, 0x7D):
            cur.append(b)
            i += 1
        else:
            if cur:
                s = bytes(cur).decode("cp932", "replace")
                if sum(1 for c in s if "\u3040" <= c <= "\u309f") >= minhira:
                    runs.append(s)
            cur = bytearray()
            i += 1
    if cur:
        s = bytes(cur).decode("cp932", "replace")
        if sum(1 for c in s if "\u3040" <= c <= "\u309f") >= minhira:
            runs.append(s)
    return runs


def main() -> int:
    data = SEEN.read_bytes()
    after = {r["idx"]: r for r in json.loads(
        (Path(__file__).resolve().parent / "p10_after.json").read_text(encoding="utf-8"))}
    rows = []
    for idx, (offs, ln) in enumerate(read_toc(data)):
        if offs <= 0 or ln <= 0 or offs + ln > len(data):
            continue
        body = _apply_xor2(_scenario_body(data[offs:offs + ln])[0], KEYS)
        runs = prose_runs(body)
        emitted = b"".join(ScenarioParser(body).parse()).decode("cp932", "replace")
        blind = sum(len(r) for r in runs)
        # how many prose runs do not appear anywhere in the emitted text
        miss = [r for r in runs if r.rstrip("# ").strip() not in emitted]
        rows.append({"idx": idx, "blen": len(body),
                     "emitted_chars": after[idx]["chars"],
                     "blind_runs": len(runs), "blind_chars": blind,
                     "miss_runs": len(miss), "miss_chars": sum(len(r) for r in miss),
                     "miss_sample": miss[:4]})
    OUT.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"blocks={len(rows)}")
    print(f"blind prose runs total={sum(r['blind_runs'] for r in rows)} "
          f"chars={sum(r['blind_chars'] for r in rows)}")
    print(f"missed runs={sum(r['miss_runs'] for r in rows)} "
          f"chars={sum(r['miss_chars'] for r in rows)}")
    print("\nblocks with the most missed prose:")
    for r in sorted(rows, key=lambda r: -r["miss_chars"])[:20]:
        print(f"  {r['idx']:5d} blen={r['blen']:7d} emitted={r['emitted_chars']:7d} "
              f"blind={r['blind_chars']:6d} miss={r['miss_chars']:6d} | {r['miss_sample'][:2]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
