#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""LB2 probe 10: post-fix measurement.

Uses the *shipped* `engine_reallive.ScenarioParser` (after the `0x40` text
literal fix) and reports, per block:

  n / chars   records extract_reallive would emit
  walk_end    where the opcode walk stops
  truncated   walk ended before the block's own 0x00

Compares against p5_records.json (the pre-fix numbers).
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
SPEAKER = re.compile(r"^【([^】]{1,24})】\s*(.*)$", re.S)
OUT = Path(__file__).resolve().parent / "p10_after.json"


def clean(text: str) -> str:
    if "\ufffd" in text:
        text = text.replace("\ufffd", "")
    if not text:
        return ""
    n = len(text)
    cjk = sum(1 for c in text if "\u4e00" <= c <= "\u9fff" or "\u3040" <= c <= "\u30ff")
    ctrl = sum(1 for c in text if ord(c) < 0x20 or 0xE000 <= ord(c) <= 0xF8FF)
    if cjk / n < 0.15 or ctrl:
        return ""
    return text


class EndParser(ScenarioParser):
    def __init__(self, block: bytes) -> None:
        super().__init__(block)
        self.end = -1

    def parse(self):
        out = super().parse()
        self.end = self.cur.p
        return out


def main() -> int:
    data = SEEN.read_bytes()
    old = {r["idx"]: r for r in json.loads(
        (Path(__file__).resolve().parent / "p5_records.json").read_text(encoding="utf-8"))}
    rows = []
    for idx, (offs, ln) in enumerate(read_toc(data)):
        if offs <= 0 or ln <= 0 or offs + ln > len(data):
            continue
        body = _apply_xor2(_scenario_body(data[offs:offs + ln])[0], KEYS)
        p = EndParser(body)
        n = chars = 0
        for raw in p.parse():
            t = raw.decode("cp932", "replace").strip().strip('"')
            if not t:
                continue
            t = clean(t)
            if not t:
                continue
            m = SPEAKER.match(t)
            if m and m.group(2).strip():
                n += 1
                chars += len(m.group(2).strip())
            else:
                text = t.replace("「", "").replace("」", "") if m else t
                if text.strip():
                    n += 1
                    chars += len(text.strip())
        o = old[idx]
        rows.append({
            "idx": idx, "blen": len(body), "n": n, "chars": chars,
            "walk_end": p.end, "truncated": p.end < len(body) - 1,
            "old_n": o["xor2_n"], "old_chars": o["xor2_chars"],
        })
    OUT.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"blocks={len(rows)}")
    print(f"before: scenes={sum(1 for r in rows if r['old_n'])} "
          f"records={sum(r['old_n'] for r in rows)} chars={sum(r['old_chars'] for r in rows)}")
    print(f"after : scenes={sum(1 for r in rows if r['n'])} "
          f"records={sum(r['n'] for r in rows)} chars={sum(r['chars'] for r in rows)}")
    print(f"blocks still truncated: {sum(1 for r in rows if r['truncated'])}")
    for r in rows:
        if r["truncated"]:
            print(f"  {r['idx']:5d} end={r['walk_end']:7d}/{r['blen']:7d} "
                  f"n={r['n']:5d} chars={r['chars']:6d}")
    print("\ntop gainers:")
    for r in sorted(rows, key=lambda r: -(r["chars"] - r["old_chars"]))[:12]:
        if r["chars"] == r["old_chars"]:
            break
        print(f"  {r['idx']:5d} {r['old_n']:5d}/{r['old_chars']:7d} -> "
              f"{r['n']:5d}/{r['chars']:7d}")
    lose = [r for r in rows if r["chars"] < r["old_chars"]]
    print(f"\nblocks losing chars: {len(lose)} (net {sum(r['chars'] - r['old_chars'] for r in lose):+d})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
