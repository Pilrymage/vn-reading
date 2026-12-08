#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract RealLive titles (KEY / Visual Art's) into `data/nitro_records/`.

Three things vary across releases and are all detected rather than hard-coded:

* whether each scene payload is NLS-packed or stored raw   (`_scenario_body`);
* whether the bytecode carries KEY's per-game second-level XOR — Little Busters
  EX does, so we parse a sample both ways and keep the readable one;
* whether the script is CP932 or GBK — decided once for the whole file, because
  per-string choice is defeated by lines that contain no kana.

Usage: python extract_reallive.py "<unpacked dir>" [--seen FILE] [--title NAME]
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from emit import write_book  # noqa: E402
from engine_reallive import (  # noqa: E402
    SECOND_XOR, ScenarioParser, _apply_xor2, _scenario_body, decode_with,
    pick_encoding, read_toc,
)

SPEAKER = re.compile(r"^【([^】]{1,24})】\s*(.*)$", re.S)


def prose_score(raws: list[bytes]) -> float:
    if not raws:
        return -1e9
    s = b"".join(raws).decode("cp932", "replace")
    n = max(len(s), 1)
    hira = sum(1 for c in s if "\u3040" <= c <= "\u309f")
    han = sum(1 for c in s if "\u4e00" <= c <= "\u9fff")
    half = sum(1 for c in s if "\uff61" <= c <= "\uff9f")
    bad = s.count("\ufffd")
    return (hira * 3 + han - half * 5 - bad * 10) / n


def scene_blocks(path: Path, xor2, limit: int | None = None, keep_arg_prose: bool = False):
    data = path.read_bytes()
    done = 0
    for offs, ln in read_toc(data):
        if offs <= 0 or ln <= 0 or offs + ln > len(data):
            continue
        got = _scenario_body(data[offs:offs + ln])
        if got is None:
            continue
        body = got[0]
        if xor2:
            body = _apply_xor2(body, xor2)
        raw = ScenarioParser(body, keep_arg_prose=keep_arg_prose).parse()
        if raw:
            yield raw
            done += 1
            if limit and done >= limit:
                return


def pick_xor2(path: Path) -> list[tuple[tuple[int, ...], int, int]] | None:
    keys = SECOND_XOR["LBEX"]
    plain = [r for raws in scene_blocks(path, None, 10) for r in raws]
    xored = [r for raws in scene_blocks(path, keys, 10) for r in raws]
    sp, sx = prose_score(plain), prose_score(xored)
    print(f"  xor2 probe: plain={sp:+.3f} xored={sx:+.3f} -> {'XOR2' if sx > sp else 'plain'}")
    return keys if sx > sp else None


def build_records(path: Path, xor2, keep_arg_prose: bool = False):
    raws_by_scene = list(scene_blocks(path, xor2, keep_arg_prose=keep_arg_prose))
    if not raws_by_scene:
        return [], "cp932", 0
    flat = [r for scene in raws_by_scene for r in scene]
    enc = pick_encoding(flat)
    records: list[dict] = []
    for scene in raws_by_scene:
        records.append({"kind": "pagebreak", "speaker": "", "text": ""})
        for raw in scene:
            t = decode_with(raw, enc).strip().strip('"')
            if not t:
                continue
            t = clean(t)
            if not t:
                continue
            m = SPEAKER.match(t)
            if m and m.group(2).strip():
                records.append({"kind": "speech", "speaker": m.group(1), "text": m.group(2).strip()})
            else:
                text = t.replace("「", "").replace("」", "") if m else t
                if text.strip():
                    records.append({"kind": "narration", "speaker": "", "text": text.strip()})
    return records, enc, len(raws_by_scene)


def clean(text: str) -> str:
    """Drop desync debris: replacement chars and strings that are mostly noise.

    A handful of scenes desync at the end of their opcode stream, so a few code
    bytes get read as a "string". Those decode into U+FFFD runs; CI treats any
    replacement character as a hard error, and rightly so, because they reach the
    reader. Prose keeps its kana and han, so the ratio test separates the two.
    """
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


def find_seen(root: Path) -> Path | None:
    for name in ("SEEN.TXT", "Seen.txt", "seen.txt"):
        for p in root.rglob(name):
            if p.stat().st_size > 100_000:
                return p
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("root", help="unpacked game dir (name or absolute path)")
    ap.add_argument("--seen")
    ap.add_argument("--title")
    ap.add_argument("--no-xor2", action="store_true")
    ap.add_argument("--arg-prose", action="store_true",
                    help="also keep call-argument literals that read as Japanese prose "
                         "(Little Busters prints minigame lines and choice buttons that way)")
    args = ap.parse_args()

    root = Path(args.root)
    if not root.exists():
        root = Path(r"F:\Galgame\_extract") / args.root
    seen = Path(args.seen) if args.seen else find_seen(root)
    if not seen:
        print(f"no Seen file under {root}", file=sys.stderr)
        return 2
    print(f"seen: {seen}  {seen.stat().st_size} B")

    xor2 = None if args.no_xor2 else pick_xor2(seen)
    records, enc, scenes = build_records(seen, xor2, keep_arg_prose=args.arg_prose)
    if not records:
        print("no records", file=sys.stderr)
        return 3
    print(f"  scenes={scenes} codec={enc}")
    write_book(
        root=args.title or root.name,
        records=records,
        file=seen.name,
        codec=enc,
        engine="reallive",
        note=(f"{scenes} scenes; xor2={'yes' if xor2 else 'no'}; per-block NLS/raw auto"
              + ("; 0x40 text literals + call-argument prose" if args.arg_prose else "")),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
