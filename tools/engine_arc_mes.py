#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Silky's / GSIWin `.MES` script: locate scripts and pull their strings.

`.MES` layout (from GSIWinReTool's `ScriptFile.Load`, MIT-licensed C# tool):
    u32 label_count
    u32 exlabel_count
    u32 label[label_count]        (script addresses)
    u32 exlabel[exlabel_count]
    code...                       opcodes; `Msg` carries a compressed cp932
                                  string, `Msg2`/`PushString` a plain
                                  NUL-terminated one in the build's encoding

Finding the start of a `.MES` inside an archive needs no index: the two counts
plus a monotonically increasing label array is a signature that random bytes do
not produce, so a scan over the whole container recovers every script *and* its
file order (payloads are stored in index order).
"""
from __future__ import annotations

import re
import struct
import sys
from pathlib import Path

HAN = re.compile(r"[\u4e00-\u9fff]")
KANA = re.compile(r"[\u3040-\u30ff]")
# full-width / CJK punctuation that only real prose carries
PROSE = re.compile(r"[\u3001\u3002\uff01\uff1f\u2026\u300c\u300d\u300e\u300f\uff08\uff09\uff1a\uff1b]")
BAN = re.compile(r"[\uff61-\uff9f\u0080-\u00ff\ufffd]")


def find_mes(blob: bytes, max_labels: int = 4000) -> list[tuple[int, int, int]]:
    """(offset, label_count, exlabel_count) for every plausible `.MES` start."""
    out: list[tuple[int, int, int]] = []
    n = len(blob)
    for o in range(0, n - 16, 4):
        lab, ex = struct.unpack_from("<II", blob, o)
        if not (0 < lab <= max_labels) or ex > max_labels:
            continue
        codes = o + 8 + (lab + ex) * 4
        if codes + 32 >= n:
            continue
        vals = struct.unpack_from(f"<{lab}I", blob, o + 8)
        if any(v <= 0 or v > n for v in vals):
            continue
        inc = sum(1 for a, b in zip(vals, vals[1:]) if b > a)
        if lab > 3 and inc < lab * 0.75:
            continue
        # the code region must start with a low opcode byte
        if blob[codes] > 0x40:
            continue
        out.append((o, lab, ex))
    return out


def mes_strings(blob: bytes, off: int, codec: str = "gbk",
                min_len: int = 2) -> list[str]:
    """Prose strings of one `.MES`, in code order.

    Skips the two label tables, then reads NUL-separated runs.  The Chinese
    patch stores its strings uncompressed (GSIWinReTool only uses the custom
    `ReadCompressedString` when the build's codepage is 932), so a plain split
    is exactly right there; on cp932 builds this yields only the subset of
    strings that use `Msg2`/`PushString`.
    """
    lab, ex = struct.unpack_from("<II", blob, off)
    start = off + 8 + (lab + ex) * 4
    end = min(len(blob), start + 400_000)
    out: list[str] = []
    pos = start
    while pos < end:
        z = blob.find(b"\x00", pos, end)
        if z < 0:
            break
        raw = blob[pos:z]
        if len(raw) >= min_len:
            try:
                s = raw.decode(codec)
            except UnicodeDecodeError:
                s = None
            if s and not BAN.search(s):
                han = len(HAN.findall(s))
                kana = len(KANA.findall(s))
                if han + kana >= 2 and (PROSE.search(s) or len(s) >= 6):
                    out.append(s)
        pos = z + 1
    return out


def main() -> None:
    codec = "gbk"
    args = sys.argv[1:]
    if args and args[0].startswith("-"):
        codec = args[0][1:]
        args = args[1:]
    for a in args:
        p = Path(a)
        blob = p.read_bytes()
        hits = find_mes(blob)
        print(f"=== {p.name} {len(blob)}B  mes-candidates={len(hits)} codec={codec}")
        for off, lab, ex in hits[:6]:
            ss = mes_strings(blob, off, codec)
            print(f"   @0x{off:x} labels={lab} ex={ex} strings={len(ss)}")
            for s in ss[:4]:
                print(f"      {s[:70]!r}")


if __name__ == "__main__":
    main()
