#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Moon. (Tactics AVG32) extractor — disc image reader + script splitter.

The ``.cdi`` is a DiscJuggler image: an ISO9660 payload with *encrypted*
directory records, so the file tree cannot be walked directly.  The scenario
data itself, however, is stored as plain Shift-JIS record streams, so this
module locates them by content instead of by directory structure.

AVG32 scenario text format (learned from the bytes)::

    15 01 02 <Shift-JIS body> 05 00
    ...  (BG004 / *CGSY01 / A_RAD are resource commands interleaved)

``body`` may carry ``\\x01`` as a line break.  A speaker line looks like
``晴香「行き止まりね…」``; everything else is narration.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from emit import write_book  # noqa: E402

ROOT = "047-Moon."
CDI = Path(r"F:\Galgame\_extract\047-Moon\MOON..cdi")

REC = re.compile(rb"\x15\x01\x02")
TERM = re.compile(rb"\x05\x00")
SPEAKER = re.compile(r"^([\u4e00-\u9fff\u3040-\u30ffA-Za-z][\u4e00-\u9fff\u3040-\u30ffA-Za-z0-9・ー]{0,10})「(.*)」$", re.S)
NAME = re.compile(r"^[\u4e00-\u9fff\u3040-\u30ff]{1,10}$")
# resource command tails that fuse onto a record (\x28 = '(' followed by BG004,
# *_RAD, *CGSY01 ...); a record that starts with one of these is engine noise
RESOURCE = re.compile(r"^[\x00-\x1f]*\*?(BG|BO|FG|SG|CGSY|A_RAD|EV|SE|BGM)[0-9A-Z_]*[\x00-\x1f]*")
JUNK_CHARS = re.compile(r"[\x00-\x1f\ue000-\uf8ff]")


def find_script_span(data: bytes) -> tuple[int, int]:
    """Return the byte span holding the AVG32 scenario record stream.

    The image also carries an installer and manual text, so pick the cluster
    of ``15 01 02`` records with the *most* records inside a 4 MB window
    rather than the densest one.
    """
    marks = [m.start() for m in REC.finditer(data)]
    if not marks:
        return 0, 0
    best = (0, 0, -1)
    WIN = 4 << 20
    j = 0
    for i, m in enumerate(marks):
        while j < len(marks) and marks[j] < m + WIN:
            j += 1
        count = j - i
        if count > best[2]:
            best = (m, marks[j - 1], count)
    return best[0], best[1]


def main() -> None:
    data = CDI.read_bytes()
    lo, hi = find_script_span(data)
    print(f"script span 0x{lo:x}..0x{hi:x}  ({hi - lo} bytes)")
    chunk = data[lo:hi]

    records: list[dict] = []
    records.append({"kind": "part", "speaker": "", "text": "Moon. 本篇"})
    n_speech = n_narr = 0
    for m in REC.finditer(chunk):
        start = m.end()
        t = TERM.search(chunk, start)
        if not t:
            continue
        body = chunk[start:t.start()]
        if len(body) < 2 or len(body) > 1200:
            continue
        try:
            text = body.replace(b"\x01", b"\n").decode("cp932")
        except UnicodeDecodeError:
            continue
        text = re.sub(r"[ \t]+", " ", text).strip()
        if not text or sum(1 for c in text if c in "「」") and len(text) < 3:
            continue
        # a record that opens with a resource tail is a fused engine command
        if RESOURCE.match(text) or JUNK_CHARS.search(text):
            continue
        ms = SPEAKER.match(text)
        if ms and NAME.match(ms.group(1)):
            inner = ms.group(2).replace("\n", " ").strip()
            if inner:
                records.append({"kind": "speech", "speaker": ms.group(1), "text": inner})
                n_speech += 1
                continue
        if not re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", text):
            continue
        # drop lines that are pure engine noise
        if re.fullmatch(r"[A-Z_]{2,}[0-9]*", text):
            continue
        records.append({"kind": "narration", "speaker": "", "text": text})
        n_narr += 1

    print(f"speech={n_speech} narration={n_narr}")
    write_book(
        root=ROOT,
        records=records,
        file="MOON..cdi",
        codec="cp932",
        engine="avg32",
        title="Moon.",
        note="Tactics AVG32；.cdi 光盘镜像按内容定位脚本区（ISO 目录记录本身是加密的）。原文日文，无汉化。",
    )


if __name__ == "__main__":
    main()
