#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""YU-NO (AliceSoft AI5) text extraction.

Chain: `vMES.ARC` (AI5WIN archive, XOR-masked index + Silky LZSS per entry,
see engine_ai5.py) -> compiled `.MES` bytecode -> the dialogue strings that sit
in it as plain Shift-JIS.

The bytecode itself is not parsed: AI5WIN's instruction set differs from the
PC-98 AI5 documented by lime-juice, and the previous round's dead ends all came
from guessing opcode widths.  What *is* stable in this title is the shape of a
string: a run of Shift-JIS bytes that ends at a 0x00 terminator, and every one
of YU-NO's speaker lines is prefixed with `【name】`.  That gives a pattern the
bytecode cannot fake — a run only counts if cp932 decodes it cleanly and it
contains kana or kanji.

Runs that begin with `】` mean the `【name` half was cut off by an intervening
opcode; the previous run is then the speaker and the two are stitched.
"""
from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_ai5 import Ai5Arc  # noqa: E402
from emit import write_book  # noqa: E402

KANA = re.compile(r"[\u3040-\u30ff]")
CJK = re.compile(r"[\u4e00-\u9fff]")
SPEAKER_HEAD = re.compile(r"^【([^】]{1,16})】(.+)$", re.S)
SPEAKER_TAIL = re.compile(r"^【([^】]{1,16})$")
BAD = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def text_runs(data: bytes, min_bytes: int = 6) -> list[tuple[int, str]]:
    """Return (offset, text) for every NUL-delimited Shift-JIS run."""
    out = []
    i, n = 0, len(data)
    while i < n:
        b = data[i]
        if b >= 0x81 or 0x20 <= b < 0x7F:
            j = i
            while j < n:
                c = data[j]
                if 0x81 <= c <= 0x9F or 0xE0 <= c <= 0xEF:
                    if j + 1 < n and 0x40 <= data[j + 1] <= 0xFC and data[j + 1] != 0x7F:
                        j += 2
                    else:
                        break
                elif 0x20 <= c < 0x7F:
                    j += 1
                else:
                    break
            if j - i >= min_bytes:
                try:
                    s = data[i:j].decode("cp932")
                except UnicodeDecodeError:
                    s = ""
                if s and (KANA.search(s) or CJK.search(s)):
                    out.append((i, s))
            i = max(j, i + 1)
        else:
            i += 1
    return out


def clean(s: str) -> str:
    s = BAD.sub("", s).strip()
    s = s.strip("　 ")
    # lone bracket runs are the shell of a split `【name】`: no content of their own
    if s in ("【", "】", "【】", "「", "」"):
        return ""
    return s


def part_of(name: str) -> str:
    stem = name.rsplit(".", 1)[0]
    head = re.split(r"[_\-]", stem, maxsplit=1)[0]
    return head


def build_records(arc: Ai5Arc) -> tuple[list[dict], Counter]:
    records: list[dict] = []
    stats = Counter()
    for e in arc.entries:
        raw = arc.read(e)
        runs = text_runs(raw)
        if not runs:
            continue
        records.append({"kind": "part", "speaker": "", "text": f"{part_of(e['name'])}（{e['name']}）"})
        pending_speaker = ""
        for _, s in runs:
            t = clean(s)
            if not t:
                continue
            m = SPEAKER_HEAD.match(t)
            if m:
                records.append({"kind": "speech", "speaker": clean(m.group(1)), "text": clean(m.group(2))})
                stats["speech"] += 1
                pending_speaker = ""
                continue
            m = SPEAKER_TAIL.match(t)
            if m:
                pending_speaker = clean(m.group(1))
                stats["speaker_only"] += 1
                continue
            if t.startswith("】"):
                body = t[1:].strip()
                if not body:
                    continue
                if pending_speaker:
                    records.append({"kind": "speech", "speaker": pending_speaker, "text": body})
                    stats["speech_stitched"] += 1
                    pending_speaker = ""
                else:
                    records.append({"kind": "narration", "speaker": "", "text": body})
                    stats["narration_orphan"] += 1
                continue
            kind = "narration"
            if t.startswith("《") and t.endswith("》"):
                kind = "narration"
            elif len(t) <= 12 and t.endswith("？") and CJK.search(t) is None and not KANA.search(t):
                kind = "text"
            records.append({"kind": kind, "speaker": "", "text": t})
            stats["narration"] += 1
            pending_speaker = ""
    return records, stats


def main() -> int:
    root = "014-YU-NO"
    base = Path(r"F:\Galgame\_extract") / root / "YU-NO"
    arc = Ai5Arc(base / "vMES.ARC")
    print(f"{arc.path.name}: {arc.count} entries, keys={tuple(hex(k) for k in arc.keys)}")
    records, stats = build_records(arc)
    print("stats:", dict(stats))
    write_book(
        root=root,
        records=records,
        file="YU-NO/vMES.ARC",
        codec="cp932",
        engine="ai5win",
        note=("AI5WIN ARC（索引 XOR 0x33656755/0x68820811）+ Silky LZSS 解包后，"
              "从编译字节码中按 NUL 结尾的 Shift-JIS 游程抽正文；【人名】作 speaker。"
              "汉化补丁的 mes_chs.bin 未能解码（见结项报告），故为日文原文。"),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
