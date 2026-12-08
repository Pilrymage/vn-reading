#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""LB2 probe 7: blind SJIS run scan, independent of the bytecode walk.

For every TOC block (after the LBEX second XOR) find every maximal run of
plausible Shift-JIS text and count how many of those characters the current
opcode walk actually captures.  A block that holds prose but yields no records
is the only kind of block that can be "missing text"; this scan says whether
such a block exists, without trusting the walk at all.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))

from engine_reallive import (  # noqa: E402
    SECOND_XOR, ScenarioParser, _apply_xor2, _scenario_body, read_toc,
)

SEEN = Path(r"F:\Galgame\_extract\078-Little Busters\Little Busters! EX\SEEN.TXT")
KEYS = SECOND_XOR["LBEX"]


def lead(b: int) -> bool:
    return 0x81 <= b <= 0x9F or 0xE0 <= b <= 0xEF


def trail(b: int) -> bool:
    return 0x40 <= b <= 0x7E or 0x80 <= b <= 0xFC


def sjis_runs(buf: bytes, minchars: int = 4) -> list[bytes]:
    """Maximal runs of Shift-JIS text (kana/kanji/punct + inner ASCII)."""
    runs = []
    i, n = 0, len(buf)
    cur = bytearray()
    while i < n:
        b = buf[i]
        if lead(b) and i + 1 < n and trail(buf[i + 1]):
            cur += buf[i:i + 2]
            i += 2
        elif 0x20 <= b <= 0x7E and b not in (0x22, 0x28, 0x29, 0x7B, 0x7D, 0x5B, 0x5D):
            cur.append(b)
            i += 1
        else:
            if len(cur) >= minchars * 2:
                runs.append(bytes(cur))
            cur = bytearray()
            i += 1
    if len(cur) >= minchars * 2:
        runs.append(bytes(cur))
    return runs


def main() -> int:
    data = SEEN.read_bytes()
    rows = []
    for idx, (offs, ln) in enumerate(read_toc(data)):
        if offs <= 0 or ln <= 0 or offs + ln > len(data):
            continue
        body = _apply_xor2(_scenario_body(data[offs:offs + ln])[0], KEYS)
        runs = sjis_runs(body)
        seen = b"".join(ScenarioParser(body).parse())
        # chars of SJIS runs that the walk does not reproduce
        missed = [r for r in runs if r not in seen]
        rows.append({
            "idx": idx, "blen": len(body),
            "runs": len(runs),
            "run_chars": sum(len(r) for r in runs) // 2,
            "missed_runs": len(missed),
            "missed_chars": sum(len(r) for r in missed) // 2,
            "missed_sample": [r.decode("cp932", "replace")[:40] for r in missed[:4]],
        })
    out = Path(__file__).resolve().parent / "p7_sjis.json"
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"blocks={len(rows)}")
    print(f"total SJIS chars scanned={sum(r['run_chars'] for r in rows)}")
    print(f"total missed={sum(r['missed_chars'] for r in rows)}")
    print("\nblocks with >=200 missed chars:")
    for r in sorted(rows, key=lambda r: -r["missed_chars"])[:25]:
        print(f"  {r['idx']:5d} blen={r['blen']:6d} runs={r['runs']:5d} "
              f"chars={r['run_chars']:6d} missed={r['missed_chars']:6d} "
              f"| {r['missed_sample'][:2]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
