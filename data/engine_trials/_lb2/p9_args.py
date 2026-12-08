#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""LB2 probe 9: how much prose hides in *call arguments*?

`ScenarioParser` drops every string that sits inside a function-call argument
list unless the call is the message function.  In the story blocks that is
right (the strings there are date banners, CG names, `$flags`).  In the
minigame/system blocks it is wrong: the battles and the baseball game print
their lines through `msg(...)`-style calls whose text is an argument.

This probe counts, per block, the argument strings that actually read as
Japanese prose (>=1 hiragana and >=30% kana+kanji) and how many characters that
would add.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))

from engine_reallive import (  # noqa: E402
    SECOND_XOR, ScenarioParser, _apply_xor2, _scenario_body, is_lead_byte, read_toc,
)

SEEN = Path(r"F:\Galgame\_extract\078-Little Busters\Little Busters! EX\SEEN.TXT")
KEYS = SECOND_XOR["LBEX"]


class ArgParser(ScenarioParser):
    """Same walk; records call-argument strings and the owning (module, func)."""

    def __init__(self, block: bytes) -> None:
        super().__init__(block)
        self.arg_strings: list[bytes] = []
        self._depth = 0
        self._owner: tuple[int, int] | None = None

    def _function_call(self) -> None:  # noqa: D401
        # remember who owns the argument list we are about to walk
        save = self._owner
        self._owner = None
        super()._function_call()

    def _item_list(self, open_c, close_c, open_already_read=False) -> None:
        if open_c == b"(":
            self._depth += 1
        try:
            super()._item_list(open_c, close_c, open_already_read)
        finally:
            if open_c == b"(":
                self._depth -= 1

    def _quoted_string(self) -> None:
        start = self.cur.p
        super()._quoted_string()
        raw = self.cur.b[start:self.cur.p]
        if self._depth and raw:
            self.arg_strings.append(raw)


def prose(raw: bytes) -> str | None:
    s = raw.decode("cp932", "replace").strip()
    s = s.strip('"').strip()
    if len(s) < 4:
        return None
    hira = sum(1 for c in s if "\u3040" <= c <= "\u309f")
    han = sum(1 for c in s if "\u4e00" <= c <= "\u9fff")
    bad = s.count("\ufffd")
    if bad or not hira:
        return None
    if (hira * 2 + han) / len(s) < 0.3:
        return None
    return s


def main() -> int:
    data = SEEN.read_bytes()
    rows = []
    for idx, (offs, ln) in enumerate(read_toc(data)):
        if offs <= 0 or ln <= 0 or offs + ln > len(data):
            continue
        body = _apply_xor2(_scenario_body(data[offs:offs + ln])[0], KEYS)
        p = ArgParser(body)
        base = [r.decode("cp932", "replace") for r in p.parse()]
        good = [s for s in (prose(r) for r in p.arg_strings) if s]
        rows.append({
            "idx": idx, "blen": len(body),
            "arg_strings": len(p.arg_strings),
            "prose": len(good),
            "prose_chars": sum(len(s) for s in good),
            "sample": good[:3],
        })
    out = Path(__file__).resolve().parent / "p9_args.json"
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    p5 = {r["idx"]: r for r in json.loads(
        (Path(__file__).resolve().parent / "p5_records.json").read_text(encoding="utf-8"))}
    zero = [r for r in rows if p5[r["idx"]]["xor2_n"] == 0]
    print(f"blocks={len(rows)}")
    print(f"all blocks: arg prose strings={sum(r['prose'] for r in rows)} "
          f"chars={sum(r['prose_chars'] for r in rows)}")
    print(f"zero-record blocks: {len(zero)}  arg prose={sum(r['prose'] for r in zero)} "
          f"chars={sum(r['prose_chars'] for r in zero)}")
    print("\nzero-record blocks with arg prose:")
    for r in sorted(zero, key=lambda r: -r["prose_chars"])[:20]:
        print(f"  {r['idx']:5d} blen={r['blen']:7d} args={r['arg_strings']:5d} "
              f"prose={r['prose']:4d} chars={r['prose_chars']:5d} | {r['sample'][:1]}")
    print("\nstory blocks gaining arg prose (top 12):")
    story = [r for r in rows if p5[r["idx"]]["xor2_n"] > 0]
    for r in sorted(story, key=lambda r: -r["prose_chars"])[:12]:
        print(f"  {r['idx']:5d} prose={r['prose']:4d} chars={r['prose_chars']:5d} "
              f"| {r['sample'][:1]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
