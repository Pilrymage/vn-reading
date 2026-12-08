#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""LB2 probe 8: prototype the `0x40 <u16> <raw literal>` fix and measure it.

RealLive's dialogue line is emitted as

    0a <line:u16> 40 <id:u16> <raw Shift-JIS bytes> 23 00 03 11 ...

The stock walker treats 0x40 as "consume two bytes" and then lets the generic
`_read` dispatch re-scan the text, where a literal `(`, `)`, `{`, `}` or `"`
inside the line is mistaken for syntax and derails the block.

This probe subclasses ScenarioParser with a speculative literal reader gated on
"the bytes after the u16 really look like Shift-JIS prose", and reports what
each block would yield before/after.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))

from engine_reallive import (  # noqa: E402
    SECOND_XOR, ScenarioParser, _apply_xor2, _scenario_body, is_lead_byte, read_toc,
)

SEEN = Path(r"F:\Galgame\_extract\078-Little Busters\Little Busters! EX\SEEN.TXT")
KEYS = SECOND_XOR["LBEX"]
SPEAKER = re.compile(r"^【([^】]{1,24})】\s*(.*)$", re.S)


class TextParser(ScenarioParser):
    """ScenarioParser + the 0x40 text literal."""

    def __init__(self, block: bytes, enable: bool = True) -> None:
        super().__init__(block)
        self.enable = enable
        self.literals = 0

    def _read(self) -> bool:
        if self.enable and self.cur.peek() == 0x40:
            self.cur.u8()
            self.cur.u16()
            if self._literal():
                return True
            return True
        return super()._read()

    def _literal(self) -> bool:
        b = self.cur.b
        n = len(b)
        p = q = self.cur.p
        sjis = ascii_ok = other = 0
        while q < n:
            c = b[q]
            if c in (0x23, 0x00, 0x0A):
                break
            if is_lead_byte(c) and q + 1 < n and 0x40 <= b[q + 1] <= 0xFC:
                sjis += 1
                q += 2
            elif 0x20 <= c <= 0x7E:
                ascii_ok += 1
                q += 1
            else:
                other += 1
                q += 1
            if q - p > 4096:
                break
        if sjis < 2 or other > 0 or q <= p:
            return False
        self.texts.append(b[p:q])
        self.cur.p = q
        self.literals += 1
        return True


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


def records_for(body: bytes, parser=ScenarioParser) -> tuple[int, int]:
    n = chars = 0
    for raw in parser(body).parse():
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
    return n, chars


def main() -> int:
    data = SEEN.read_bytes()
    rows = []
    for idx, (offs, ln) in enumerate(read_toc(data)):
        if offs <= 0 or ln <= 0 or offs + ln > len(data):
            continue
        body = _apply_xor2(_scenario_body(data[offs:offs + ln])[0], KEYS)
        on, oc = records_for(body, ScenarioParser)
        nn, nc = records_for(body, TextParser)
        rows.append({"idx": idx, "blen": len(body),
                     "old_n": on, "old_chars": oc,
                     "new_n": nn, "new_chars": nc})
    out = Path(__file__).resolve().parent / "p8_textop.json"
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"blocks={len(rows)}")
    print(f"old: scenes={sum(1 for r in rows if r['old_n'])} "
          f"records={sum(r['old_n'] for r in rows)} chars={sum(r['old_chars'] for r in rows)}")
    print(f"new: scenes={sum(1 for r in rows if r['new_n'])} "
          f"records={sum(r['new_n'] for r in rows)} chars={sum(r['new_chars'] for r in rows)}")
    gained = sorted(rows, key=lambda r: -(r["new_chars"] - r["old_chars"]))
    print("\ntop gainers (idx  old_n/old_chars -> new_n/new_chars):")
    for r in gained[:20]:
        if r["new_chars"] == r["old_chars"] and r["new_n"] == r["old_n"]:
            continue
        print(f"  {r['idx']:5d} blen={r['blen']:7d}  {r['old_n']:5d}/{r['old_chars']:7d}"
              f" -> {r['new_n']:5d}/{r['new_chars']:7d}")
    lost = [r for r in rows if r["new_n"] < r["old_n"] or r["new_chars"] < r["old_chars"]]
    print(f"\nblocks that lose anything: {len(lost)}")
    for r in lost[:10]:
        print(f"  {r['idx']:5d} {r['old_n']}/{r['old_chars']} -> {r['new_n']}/{r['new_chars']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
