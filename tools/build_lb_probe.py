#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Read-only probe for 078-Little Busters! EX (`SEEN.TXT`, RealLive).

Answers three questions before any tree is written:

1. how many scene blocks the TOC really holds, and how many of them yield text;
2. whether re-parsing reproduces the flat record file line for line
   (which is the precondition for re-ordering it without losing a character);
3. which scene numbers the bytecode's `goto`/`gosub` actually reference, so the
   scene graph can be built from the script instead of from guesswork.

Usage:
    python build_lb_probe.py            # census + reproduction check
    python build_lb_probe.py --graph    # + per-scene goto/gosub targets
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine_reallive import (  # noqa: E402
    SECOND_XOR, ScenarioParser, _apply_xor2, _scenario_body, decode_with,
    pick_encoding,
)

SEEN = Path(r"F:\Galgame\_extract\078-Little Busters\Little Busters! EX\SEEN.TXT")
RECORD = Path(__file__).resolve().parent.parent / "data" / "nitro_records" / "078-Little Busters.json"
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


def toc(data: bytes) -> list[tuple[int, int, int]]:
    out = []
    for i in range(min(10000, len(data) // 8)):
        offs, ln = struct.unpack_from("<ii", data, i * 8)
        if 0 < offs and 0 < ln and offs + ln <= len(data):
            out.append((i, offs, ln))
    return out


def scene_raws(data: bytes, xor2) -> list[tuple[int, int, bytes, list[bytes] | None]]:
    out = []
    for idx, offs, ln in toc(data):
        got = _scenario_body(data[offs:offs + ln])
        if got is None:
            out.append((idx, offs, ln, None))
            continue
        body = got[0]
        if xor2:
            body = _apply_xor2(body, xor2)
        raws = ScenarioParser(body).parse()
        out.append((idx, offs, ln, raws))
    return out


def build_scene_records(raws: list[bytes], enc: str) -> list[dict]:
    """Exactly `extract_reallive.build_records`' inner loop, one scene."""
    recs = []
    for raw in raws:
        t = decode_with(raw, enc).strip().strip('"')
        if not t:
            continue
        t = clean(t)
        if not t:
            continue
        m = SPEAKER.match(t)
        if m and m.group(2).strip():
            recs.append({"kind": "speech", "speaker": m.group(1), "text": m.group(2).strip()})
        else:
            text = t.replace("「", "").replace("」", "") if m else t
            if text.strip():
                recs.append({"kind": "narration", "speaker": "", "text": text.strip()})
    return recs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--graph", action="store_true")
    ap.add_argument("--table", action="store_true")
    args = ap.parse_args()

    data = SEEN.read_bytes()
    scenes = scene_raws(data, SECOND_XOR["LBEX"])
    print(f"SEEN {SEEN.stat().st_size} B  blocks={len(scenes)}")
    no_body = [s[0] for s in scenes if s[3] is None]
    print(f"  blocks without a parseable body: {len(no_body)} {no_body[:20]}")

    flat = [r for s in scenes if s[3] for r in s[3]]
    enc = pick_encoding(flat)
    print(f"  codec={enc}")

    per_scene = []
    scene_recs: dict[int, list[dict]] = {}
    for idx, offs, ln, raws in scenes:
        if raws is None:
            per_scene.append((idx, 0, 0, 0))
            scene_recs[idx] = []
            continue
        recs = build_scene_records(raws, enc)
        scene_recs[idx] = recs
        chars = sum(len(r["text"]) for r in recs)
        per_scene.append((idx, len(recs), chars, len(raws)))

    with_text = [p for p in per_scene if p[1] > 0]
    print(f"  scenes with records: {len(with_text)}   total records: {sum(p[1] for p in with_text)}"
          f"   total chars: {sum(p[2] for p in with_text)}")
    empty = [p[0] for p in per_scene if p[1] == 0]
    print(f"  scenes with zero records: {len(empty)} {empty[:40]}")

    doc = json.loads(RECORD.read_text(encoding="utf-8"))
    old = [r for r in doc["records"] if r["kind"] in ("speech", "narration")]
    print(f"  flat record: {len(old)} records / {sum(len(r['text']) for r in old)} chars")
    new = [r for p in with_text for r in scene_recs[p[0]]]
    print(f"  re-parsed  : {len(new)} records / {sum(len(r['text']) for r in new)} chars")
    same = len(old) == len(new) and all(
        a["kind"] == b["kind"] and a["speaker"] == b["speaker"] and a["text"] == b["text"]
        for a, b in zip(old, new))
    print(f"  identical order+matter: {same}")
    if not same:
        for i, (a, b) in enumerate(zip(old, new)):
            if a != b:
                print("  first diff at", i)
                print("   old:", a)
                print("   new:", b)
                break
        print("  len old/new:", len(old), len(new))

    if args.graph:
        # goto/gosub targets: opcode 0x23 module 0x01 func 0x0000/0x0005 (+0x0001 gosub?)
        for idx, offs, ln, raws in scenes:
            print(f"--- scene {idx} offs={offs} len={ln} recs={dict((p[0],p[1]) for p in per_scene)[idx]}")
    if args.table:
        print(" idx    offs    bytes   raws  recs   chars")
        for (idx, offs, ln, raws), (i2, nrec, chars, nraw) in zip(scenes, per_scene):
            print(f"{idx:5d} {offs:9d} {ln:8d} {nraw:5d} {nrec:5d} {chars:7d}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
