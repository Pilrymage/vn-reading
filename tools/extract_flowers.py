#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""FLOWERS 秋篇 (Innocent Grey / IGA engine) -> book records.

Layers, all verified byte-by-byte this round:

1. `script.iga` = IGA0 archive.  Payload XORed with (i + 2) per file
   (engine_iga.py).  The archive holds 71 compiled `.s` scripts.
2. Each `.s` is itself XORed with 0xFF (the trick igscript's `Crypt` uses).
3. Inside, instructions are `u16 opcode, u16 opnum`; sub-titles use opcode
   0x043F/0x0400 with `opnum = len << 8`, so the bytes read `3F 04 00 <len>`
   followed by a Shift-JIS string.  The declared length is a ceiling — the real
   string stops at a NUL 2-4 bytes earlier (measured over 63 sub-titles).
4. A fragment starting with `＃` is the *speaker name* for the next line
   (`＃譲葉`, `＃ネリネ`, ... ~5.5k of them); everything else is body text.

The Chinese patch (`FLOWERS_CHS.exe`, 36.5 MB) carries five IGA0 blobs with the
same archive ids as the loose `.iga` files, i.e. it *is* a translated build, but
its payloads are re-enciphered (index still plaintext, names/payload not) and a
36 MB packed exe is out of scope here — so this book is the Japanese original,
tagged 生肉.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_iga import IgaArchive  # noqa: E402
from emit import write_book  # noqa: E402
from engine_iga_script import script_texts  # noqa: E402

NAME_MARK = "＃"
PART_PREFIX = re.compile(r"^(\d{2})[a-z]?_")


def part_of(name: str) -> str:
    m = PART_PREFIX.match(name)
    if m:
        return f"第{m.group(1)}章"
    head = name.split("_")[0]
    return head


def build(iga: str) -> tuple[list[dict], dict]:
    rows = script_texts(iga)
    records: list[dict] = []
    stats = {"speech": 0, "narration": 0, "single": 0}
    prev_part = ""
    for name, texts in rows:
        part = part_of(name)
        if part != prev_part:
            records.append({"kind": "part", "speaker": "", "text": part})
            prev_part = part
        pending = ""
        for t in texts:
            t = t.strip()
            if not t:
                continue
            if t.startswith(NAME_MARK):
                nm = t[len(NAME_MARK):].strip()
                if nm and len(nm) <= 16:
                    pending = nm
                continue
            if pending:
                records.append({"kind": "speech", "speaker": pending, "text": t})
                stats["speech"] += 1
                pending = ""
                continue
            kind = "speech" if t.startswith("「") else "narration"
            records.append({"kind": kind, "speaker": "", "text": t})
            stats["speech" if kind == "speech" else "narration"] += 1
    return records, stats


def main() -> int:
    root = "034-Flowers"
    iga = Path(r"F:\Galgame\_extract") / root / "FLOWERS 秋篇" / "script.iga"
    records, stats = build(str(iga))
    print("stats:", stats, "records:", len(records))
    write_book(
        root=root,
        records=records,
        file="FLOWERS 秋篇/script.iga",
        codec="cp932",
        engine="iga",
        note=("IGA0 归档（载荷 XOR i+2）+ .s 整文件 XOR 0xFF；正文取自 opcode "
              "0x043F/0x0400 的 Shift-JIS 字符串，＃开头片段作说话人。"
              "汉化版内嵌在 FLOWERS_CHS.exe 里且二次加密，未能解开，故为日文原文。"),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

