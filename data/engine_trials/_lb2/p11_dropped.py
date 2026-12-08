#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""LB2 probe 11: prose that is still dropped, and why.

After the `0x40` fix the walk reaches the end of every block, yet 224 blocks
still emit no records.  Two candidate reasons are left:

  a) unquoted / quoted strings that sit *inside a function call argument list*,
     which `_quoted_string`/`_unquoted_string` drop on purpose (they are usually
     resource names such as `BT_KOE_ACA00`);
  b) the block genuinely holds no text.

This probe harvests every string the walk sees (including argument strings) and
keeps only what reads as Japanese prose, so we can state the exact size of what
is still on the table.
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
OUT = Path(__file__).resolve().parent / "p11_dropped.json"


class Hoard(ScenarioParser):
    """Keeps every literal the walk touches, argument strings included."""

    def __init__(self, block: bytes) -> None:
        super().__init__(block)
        self.all: list[bytes] = []

    def _quoted_string(self) -> None:
        start = self.cur.p
        super()._quoted_string()
        if self.cur.p > start + 2:
            self.all.append(self.cur.b[start:self.cur.p])

    def _unquoted_string(self) -> None:
        start = self.cur.p
        super()._unquoted_string()
        if self.cur.p > start:
            self.all.append(self.cur.b[start:self.cur.p])


def is_prose(raw: bytes) -> str | None:
    s = raw.decode("cp932", "replace").strip().strip('"').strip()
    if len(s) < 4:
        return None
    if "\ufffd" in s:
        return None
    hira = sum(1 for c in s if "\u3040" <= c <= "\u309f")
    han = sum(1 for c in s if "\u4e00" <= c <= "\u9fff")
    if hira == 0:
        return None
    if (hira * 2 + han) / len(s) < 0.3:
        return None
    if any(ord(c) < 0x20 for c in s):
        return None
    return s


def main() -> int:
    data = SEEN.read_bytes()
    after = {r["idx"]: r for r in json.loads(
        (Path(__file__).resolve().parent / "p10_after.json").read_text(encoding="utf-8"))}
    rows = []
    for idx, (offs, ln) in enumerate(read_toc(data)):
        if offs <= 0 or ln <= 0 or offs + ln > len(data):
            continue
        body = _apply_xor2(_scenario_body(data[offs:offs + ln])[0], KEYS)
        p = Hoard(body)
        kept = {bytes(r) for r in p.parse()}
        extra = [s for s in (is_prose(r) for r in p.all if bytes(r) not in kept) if s]
        rows.append({"idx": idx, "blen": len(body),
                     "n": after[idx]["n"], "chars": after[idx]["chars"],
                     "extra_n": len(extra), "extra_chars": sum(len(s) for s in extra),
                     "sample": extra[:4]})
    OUT.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

    zero = [r for r in rows if r["n"] == 0]
    print(f"blocks={len(rows)}")
    print(f"blocks with 0 records after the fix: {len(zero)} / {len(rows)}")
    print(f"  their payload: {sum(r['blen'] for r in zero)} B")
    print(f"  dropped prose strings: {sum(r['extra_n'] for r in zero)} "
          f"chars: {sum(r['extra_chars'] for r in zero)}")
    print(f"\nall blocks, dropped prose: {sum(r['extra_n'] for r in rows)} "
          f"chars: {sum(r['extra_chars'] for r in rows)}")
    print("\nzero-record blocks by dropped prose:")
    for r in sorted(zero, key=lambda r: -r["extra_chars"])[:15]:
        print(f"  {r['idx']:5d} blen={r['blen']:7d} n={r['extra_n']:4d} "
              f"chars={r['extra_chars']:5d} | {r['sample'][:2]}")
    print("\nstory blocks by dropped prose:")
    for r in sorted([r for r in rows if r["n"]], key=lambda r: -r["extra_chars"])[:10]:
        print(f"  {r['idx']:5d} n={r['extra_n']:4d} chars={r['extra_chars']:5d} "
              f"| {r['sample'][:1]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
