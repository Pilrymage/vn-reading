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


# ---------------------------------------------------------------------------
# Full instruction walk
# ---------------------------------------------------------------------------
# scan_script above is a *text* scanner: it finds "00 <len>" patterns and skips
# anything that does not decode to kana/CJK.  The functions below walk the
# stream as the engine does, so the caller learns where every text block, image
# switch, background change, choice and jump sits.  Argument sizes are taken
# from the igscript v2.3 reference (data/engine_trials/refs/IG_igscript.cpp),
# with three corrections measured on FLOWERS 秋篇:
#
#   * every opcode in the 0x08xx family carries a 4-byte temp
#   * 0x0435 is NOT a string op (its opnum is a flag mask) -- treating it as
#     one desynchronises the whole file at the first flag switch
#   * 0x0C25/0x0C2B/0x0C2D carry two 4-byte temps and take the payload length
#     from the second temp s first u16
#
# All 71 entries of script.iga parse to exactly EOF with this table.

TEXT_OPS = (0x0400, 0x043F, 0x0A37, 0x0A3E)
# opcodes that carry a NUL-padded Shift-JIS / ASCII resource name
NAME_OPS = (0x0400, 0x043F, 0x0402, 0x040D, 0x040F, 0x0410, 0x0412,
            0x0418, 0x0425, 0x0430, 0x043C, 0x047B, 0x0499, 0x049C,
            0x04AD, 0x04B4)
CHOICE_OPS = (0x0817, 0x081D)
JUMP_OP = 0x080D
BRANCH_OPS = (0x1006, 0x1008)       # conditional: 3 temps, target in the 3rd
OGG_08_OPS = (0x081E, 0x081F, 0x0820, 0x0822, 0x0827, 0x0828, 0x082E, 0x0830)
OGG_0C_OPS = (0x0C25, 0x0C2B, 0x0C2D)
ONE_TEMP_OPS = (0x0C49, 0x0C50)
TWO_TEMP_OPS = (0x203D, 0x2042)
FOUR_TEMP_OPS = (0x1472, 0x1473)
ONE_BYTE_OPS = (0x054A, 0x0551)
END_SCRIPT_OP = 0x0401
ENDING_OP = 0x041E                  # opnum = ending id << 8
CHOICE_BEGIN_OP = 0x041C
CHOICE_END_OP = 0x041B


def _decode_cstr(raw: bytes) -> str:
    """Decode a NUL-padded cp932 resource name / text block; empty on failure."""
    s = raw.split(b"\x00")[0]
    try:
        return s.decode("cp932")
    except UnicodeDecodeError:
        return s.decode("cp932", "replace")


def walk_script(data: bytes) -> list[dict]:
    """Walk one decrypted .s file into instructions.

    Each instruction is a dict with keys off / op / opnum / name / temps.
    name is filled for the string-carrying opcodes only; temps holds the u16
    fields that follow (the jump target is temps[0] for 0x0817/0x081D/0x080D
    and temps[4] for 0x1006/0x1008).
    """
    out: list[dict] = []
    n = len(data)
    i = 0
    while i + 4 <= n:
        op = data[i] | (data[i + 1] << 8)
        opnum = data[i + 2] | (data[i + 3] << 8)
        off = i
        i += 4
        rec = {"off": off, "op": op, "opnum": opnum, "name": "", "temps": ()}
        if op in CHOICE_OPS:
            if i + 4 > n:
                break
            rec["temps"] = (data[i] | (data[i + 1] << 8),
                            data[i + 2] | (data[i + 3] << 8))
            i += 4
            ln = opnum & 0xFF
            if ln:
                rec["name"] = _decode_cstr(data[i:i + ln])
                i += ln
        elif op in NAME_OPS:
            ln = opnum >> 8
            if op == 0x0402 and ln < 4:
                ln = 0
            if ln:
                rec["name"] = _decode_cstr(data[i:i + ln])
                i += ln
        elif op in OGG_08_OPS:
            if i + 4 > n:
                break
            t1 = data[i] | (data[i + 1] << 8)
            t2 = data[i + 2] | (data[i + 3] << 8)
            rec["temps"] = (t1, t2)
            i += 4
            ln = t2 >> 8
            if ln:
                rec["name"] = _decode_cstr(data[i:i + ln])
                i += ln
        elif op in BRANCH_OPS:
            if i + 12 > n:
                break
            rec["temps"] = tuple(
                data[i + k] | (data[i + k + 1] << 8) for k in range(0, 12, 2))
            i += 12
        elif op in OGG_0C_OPS:
            if i + 8 > n:
                break
            t = tuple(data[i + k] | (data[i + k + 1] << 8) for k in range(0, 8, 2))
            rec["temps"] = t
            i += 8
            ln = t[2]
            if ln:
                rec["name"] = _decode_cstr(data[i:i + ln])
                i += ln
        elif op in ONE_TEMP_OPS:
            i += 4
        elif op in TWO_TEMP_OPS:
            i += 8
        elif op in FOUR_TEMP_OPS:
            i += 16
        elif op in ONE_BYTE_OPS:
            i += 1
        elif (op >> 8) == 0x08:
            if i + 4 > n:
                break
            rec["temps"] = (data[i] | (data[i + 1] << 8),
                            data[i + 2] | (data[i + 3] << 8))
            i += 4
        if i > n:
            i = n
        out.append(rec)
    return out


def script_walks(iga_path, blob=None):
    """Return [(entry_name, instructions)] for every .s in the archive."""
    arc = IgaArchive(blob if blob is not None else iga_path)
    return [(e["name"], walk_script(bytes(c ^ 0xFF for c in arc.read(e))))
            for e in arc.entries]

def script_texts(iga_path: str | Path, blob: bytes | None = None):
    """Return [(entry_name, [text fragments])] for every `.s` in the archive."""
    arc = IgaArchive(blob if blob is not None else iga_path)
    return [(e["name"], scan_script(bytes(c ^ 0xFF for c in arc.read(e))))
            for e in arc.entries]
