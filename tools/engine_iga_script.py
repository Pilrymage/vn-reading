#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Innocent Grey compiled script (`.s` inside an IGA archive) text scan.

Two layers, both confirmed on FLOWERS 秋篇:

1. `script.iga` is an IGA0 archive (engine_iga.py); each entry's payload is
   XORed with (i + 2).
2. The `.s` file is *itself* XORed with 0xFF (the same trick igscript's
   `Crypt` uses for Innocent Grey titles).  After that it is a stream of
   `u16 opcode, u16 opnum` instructions; text-bearing ones carry a raw
   Shift-JIS string whose length sits in the high byte of opnum, i.e. the
   bytes after the opcode read `00 <len>`.

Text opcodes seen here:
    0x043F / 0x0400   subtitle (dialogue + narration)
    0x0A37 / 0x0A3E   long subtitle, length in a separate u16
    0x0402            short "s" string (labels, choices)

The scan is pattern-based rather than a full instruction walk: IG_tools'
igscript was written for the 2012 titles and drifts on 2015+ opcodes, while the
`00 <len> <bytes>` pattern is self-delimiting and a mis-hit fails a clean cp932
decode.  The declared length is an upper bound: measured over 63 sub-titles the
string ends 2-4 bytes earlier at a NUL pad byte.
"""
from __future__ import annotations

import re
from pathlib import Path

from engine_iga import IgaArchive

TEXT_OPCODES = {
    0x043F: "opnum",
    0x0400: "opnum",
    0x0402: "opnum",
    0x0A37: "u16",
    0x0A3E: "u16",
}

KANA = re.compile(r"[\u3040-\u30ff]")
CJK = re.compile(r"[\u4e00-\u9fff]")
CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def decode_text(raw: bytes) -> str | None:
    """cp932 decode, or None when the bytes are not clean Japanese text."""
    if not raw:
        return None
    try:
        s = raw.decode("cp932")
    except UnicodeDecodeError:
        return None
    if CTRL.search(s):
        return None
    if s.count("?") > 1:
        return None
    return s


def scan_script(data: bytes) -> list[str]:
    """Return the text fragments of one decrypted `.s` file, in order."""
    out: list[str] = []
    n = len(data)
    i = 0
    while i < n - 4:
        op = data[i] | (data[i + 1] << 8)
        mode = TEXT_OPCODES.get(op)
        if mode is None:
            i += 1
            continue
        if mode == "opnum":
            if data[i + 2] != 0:
                i += 1
                continue
            ln = data[i + 3]
            start = i + 4
        else:
            ln = (data[i + 6] | (data[i + 7] << 8)) if i + 8 <= n else 0
            start = i + 8
        if not ln or start + ln > n:
            i += 1
            continue
        z = data.find(b"\x00", start, start + ln + 1)
        if z >= 0:
            ln = z - start
        s = decode_text(data[start:start + ln])
        if s is None or not (KANA.search(s) or CJK.search(s)):
            i += 1
            continue
        out.append(s)
        i = start + ln
    return out


def script_texts(iga_path: str | Path, blob: bytes | None = None):
    """Return [(entry_name, [text fragments])] for every `.s` in the archive."""
    arc = IgaArchive(blob if blob is not None else iga_path)
    return [(e["name"], scan_script(bytes(c ^ 0xFF for c in arc.read(e))))
            for e in arc.entries]
