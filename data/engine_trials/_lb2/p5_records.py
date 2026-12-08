#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""LB2 probe 5: per-block count of records the real extractor would emit.

Replicates `extract_reallive.scene_blocks` + `clean()` exactly, for plain and
for the LBEX second XOR, and reports which blocks end up with zero survivors
while still holding kana-ish raw text (i.e. candidate real loss).
"""
from __future__ import annotations

import json
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))

from engine_reallive import (  # noqa: E402
    SECOND_XOR, ScenarioParser, _apply_xor2, _scenario_body, read_toc,
)

SEEN = Path(r"F:\Galgame\_extract\078-Little Busters\Little Busters! EX\SEEN.TXT")
KEYS = SECOND_XOR["LBEX"]
SPEAKER = re.compile(r"^【([^】]{1,24})】\s*(.*)$", re.S)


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


def records_for(body: bytes, enc: str = "cp932") -> tuple[int, int]:
    """(record count, chars) as extract_reallive.build_records would emit."""
    n = chars = 0
    for raw in ScenarioParser(body).parse():
        t = raw.decode(enc, "replace").strip().strip('"')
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


def kanaish(body: bytes) -> int:
    """How many kana/han a *lenient* decode of the raw strings finds."""
    s = b"".join(ScenarioParser(body).parse()).decode("cp932", "replace")
    return sum(1 for c in s if "\u3040" <= c <= "\u309f" or "\u4e00" <= c <= "\u9fff")


def main() -> int:
    data = SEEN.read_bytes()
    rows = []
    for idx, (offs, ln) in enumerate(read_toc(data)):
        if offs <= 0 or ln <= 0 or offs + ln > len(data):
            continue
        body = _scenario_body(data[offs:offs + ln])[0]
        xbody = _apply_xor2(body, KEYS)
        pn, pc = records_for(body)
        xn, xc = records_for(xbody)
        rows.append({
            "idx": idx, "blen": len(body),
            "plain_n": pn, "plain_chars": pc,
            "xor2_n": xn, "xor2_chars": xc,
            "plain_kanaish": kanaish(body),
            "xor2_kanaish": kanaish(xbody),
        })
    out = Path(__file__).resolve().parent / "p5_records.json"
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

    best = [r for r in rows if max(r["plain_n"], r["xor2_n"]) > 0]
    print(f"blocks={len(rows)}  blocks with >=1 record (either mode)={len(best)}")
    print(f"  xor2-only={sum(1 for r in rows if r['xor2_n'] and not r['plain_n'])}"
          f"  plain-only={sum(1 for r in rows if r['plain_n'] and not r['xor2_n'])}")
    print(f"  total xor2 records={sum(r['xor2_n'] for r in rows)} chars={sum(r['xor2_chars'] for r in rows)}")
    print(f"  total plain records={sum(r['plain_n'] for r in rows)} chars={sum(r['plain_chars'] for r in rows)}")
    zero = [r for r in rows if not r["xor2_n"]]
    print(f"\nblocks with 0 records under xor2: {len(zero)}")
    print("  of those, kana-ish bytes present (>=50):")
    for r in zero:
        if r["xor2_kanaish"] >= 50:
            print(f"   {r['idx']:5d} blen={r['blen']:6d} kanaish={r['xor2_kanaish']:6d} "
                  f"plain_kanaish={r['plain_kanaish']:6d}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
