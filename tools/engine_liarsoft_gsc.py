#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Shared Liar-soft `.gsc` bytecode parser and StoryGraph record helpers.

Supports both newer (`hdr_sz == 36`: 039 Inganock, 040 Gahkthun, 041 Sharnoth)
and older (`hdr_sz == 28`: 042 Cannonball, 043 Forest) `.gsc` formats, walking
instructions cleanly from byte 0 to `code_sz` to extract:
  - Dialogue & narration (`0x0051`) with code-segment speaker slots (`+18`)
  - Interactive player choices (`0x000e`) with branch target offsets
  - Intra-script jumps (`0x0003`, `0x0004`, `0x0005`) and variable ops (`0x0018`, `0x0048`)
  - Inter-script jumps/calls (`0x000c`, `0x000f`)
  - BG changes and Event CG displays (via game-specific callbacks or opcodes)
"""
from __future__ import annotations

import re
import sqlite3
import struct
import time
from typing import Any, Iterator

CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")
FVR_TAG_RE = re.compile(r"\^(?:g\d{2,4}|[dst]\d{1,3}|[nmb])")
GSC_TAG_RE = re.compile(r"\^(?:g\d{2,4}|[a-z]\d{0,3})")

EXPR_HI = {
    0x18, 0x19, 0x1A, 0x1B, 0x25, 0x28, 0x35, 0x38, 0x44, 0x48, 0x4A,
    0x54, 0x58, 0x68, 0x78, 0x88, 0x98, 0xA2, 0xA4, 0xA8, 0xAA, 0xB8,
    0xC8, 0xD8, 0xE4, 0xE8, 0xF1, 0xF2,
}

# Opcode byte-length tables per engine build
SIZES_040: dict[int, int] = {
    0x0000: 2, 0x0003: 6, 0x0004: 6, 0x0005: 6, 0x0008: 2, 0x0009: 2, 0x000A: 2,
    0x000C: 10, 0x000D: 6, 0x000E: 60, 0x000F: 50, 0x0010: 6,
    0x0012: 10, 0x0013: 6, 0x0014: 10, 0x0015: 6, 0x0016: 10, 0x0017: 18, 0x0018: 10,
    0x001A: 2, 0x001B: 2, 0x001C: 14, 0x001E: 26,
    0x0020: 10, 0x0021: 22, 0x0022: 22, 0x0023: 10, 0x0024: 10, 0x0025: 10, 0x0026: 18,
    0x0027: 14, 0x0028: 10, 0x0029: 10, 0x002A: 10, 0x002B: 10, 0x002C: 6,
    0x002D: 10, 0x002E: 6, 0x002F: 10, 0x0030: 26, 0x0031: 10, 0x0032: 2, 0x0034: 2, 0x0037: 2,
    0x0038: 22, 0x0039: 2, 0x003C: 14, 0x003D: 10, 0x003E: 10, 0x003F: 18, 0x0040: 10,
    0x0041: 6, 0x0042: 18, 0x0043: 6, 0x0044: 2, 0x0045: 4, 0x0046: 18,
    0x0047: 18, 0x0048: 6, 0x0049: 14, 0x004A: 6, 0x004B: 22, 0x004D: 18,
    0x0051: 30, 0x0052: 26, 0x0053: 6, 0x005A: 14, 0x005B: 18, 0x005C: 10,
    0x005D: 10, 0x005E: 6, 0x005F: 10, 0x0060: 10, 0x0061: 10, 0x0062: 10, 0x0063: 10,
    0x0064: 6, 0x0067: 14, 0x0068: 18, 0x006A: 22, 0x006B: 14, 0x006C: 26, 0x006E: 4,
    0x0079: 10, 0x0082: 18, 0x0083: 20, 0x0084: 10, 0x0085: 14, 0x0086: 14, 0x0087: 22,
    0x00C8: 46, 0x00E1: 22, 0x00E6: 6,
}

SIZES_039: dict[int, int] = {
    **SIZES_040,
    0x0030: 24,
    0x0037: 8,
    0x003E: 6,
    0x003F: 14,
    0x0040: 6,
    0x0045: 2,
    0x005C: 8,
}

SIZES_041: dict[int, int] = {
    **SIZES_039,
    0x0042: 8,
    0x005A: 4,
    0x0064: 10,
}

SIZES_042: dict[int, int] = {
    0x0001: 2, 0x0002: 2, 0x0003: 6, 0x0004: 6, 0x0005: 6, 0x0008: 2, 0x0009: 2, 0x000A: 2,
    0x000C: 6, 0x000D: 6, 0x000E: 48, 0x000F: 6, 0x0010: 6,
    0x0012: 10, 0x0013: 6, 0x0014: 10, 0x0015: 6, 0x0017: 10, 0x0018: 10,
    0x001A: 2, 0x001B: 2, 0x001C: 14, 0x001E: 26,
    0x001F: 4, 0x0020: 6, 0x0021: 22, 0x0022: 22, 0x0024: 10, 0x0025: 10, 0x0026: 18, 0x0027: 14,
    0x0028: 14, 0x0029: 6, 0x002A: 10, 0x002B: 10, 0x002C: 6, 0x002D: 10, 0x002E: 6,
    0x0031: 10, 0x0032: 8, 0x0034: 2, 0x0038: 22, 0x003C: 10, 0x003D: 6, 0x003E: 6,
    0x003F: 14, 0x0040: 6, 0x0042: 18, 0x0043: 6, 0x0045: 2, 0x0046: 18, 0x0047: 18,
    0x0049: 10, 0x004B: 18, 0x0051: 26, 0x0052: 26, 0x0053: 6, 0x005A: 6, 0x005B: 14,
    0x005C: 10, 0x005D: 6, 0x005E: 6, 0x005F: 10, 0x0060: 6, 0x0061: 10, 0x0062: 10,
    0x0063: 10, 0x006F: 10, 0x0078: 10, 0x0079: 10, 0x0084: 10, 0x00AB: 20, 0x00AE: 6,
}

SIZES_043: dict[int, int] = {
    **SIZES_042,
    0x0020: 14,
    0x0026: 14,
    0x0051: 30,
}

PROFILE_SIZES = {
    "039": SIZES_039,
    "040": SIZES_040,
    "041": SIZES_041,
    "042": SIZES_042,
    "043": SIZES_043,
}


def parse_gsc(blob: bytes, codec: str) -> tuple[int, bytes, list[str]]:
    """Return (hdr_sz, code_bytes, string_table)."""
    if len(blob) < 20:
        return 0, b"", []
    _fsz, hdr_sz, code_sz, idx_sz, _str_sz = struct.unpack_from("<5I", blob, 0)
    idx_off = hdr_sz + code_sz
    str_off = idx_off + idx_sz
    if idx_off > len(blob) or str_off > len(blob):
        return hdr_sz, b"", []
    code = blob[hdr_sz:idx_off]
    offsets = struct.unpack_from(f"<{idx_sz // 4}I", blob, idx_off) if idx_sz else ()
    strs = [blob[str_off + o:].split(b"\0")[0].decode(codec, "replace") for o in offsets]
    return hdr_sz, code, strs


def iter_instructions(
    code: bytes,
    profile: str,
) -> Iterator[tuple[int, int, bytes]]:
    """Yield (ip, op, raw_slice) walking `code` cleanly; stops if unknown opcode."""
    sizes = PROFILE_SIZES[profile]
    ip = 0
    n = len(code)
    while ip + 2 <= n:
        op = struct.unpack_from("<H", code, ip)[0]
        b0, b1 = op & 0xFF, op >> 8
        if b0 == 0 and b1 != 0:
            sz = 6 if (b1 & 0xF0) == 0xF0 else 8
        elif op in sizes:
            sz = sizes[op]
        elif b0 in (1, 2, 3, 4, 8, 0x10, 0x11) and b1 in EXPR_HI:
            sz = 6 if (b1 & 0xF0) == 0xF0 else 8
        else:
            break
        if ip + sz > n:
            break
        yield ip, op, code[ip : ip + sz]
        ip += sz


def scan_opcodes_tolerant(
    code: bytes,
    profile: str,
) -> tuple[list[tuple[int, int, bytes]], bool]:
    """Walk `code` cleanly; if a rare tail/GUI macro stops early, return (ops, walked_full)."""
    ops = list(iter_instructions(code, profile))
    walked_full = bool(ops) and (ops[-1][0] + len(ops[-1][2]) == len(code))
    return ops, walked_full


def clean_text(raw: str, *, fvr: bool = False) -> str:
    """Strip inline engine codes and control chars cleanly."""
    s = FVR_TAG_RE.sub("", raw) if fvr else GSC_TAG_RE.sub("", raw)
    s = CTRL_RE.sub("", s)
    s = s.replace("\r", "").replace("\u3000", " ")
    s = re.sub(r"[ \t]{2,}", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def sanitize_records(raw_recs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sanitize scene_sep placement (no leading/trailing/consecutive/adjacent-to-image) and text."""
    cleaned: list[dict[str, Any]] = []
    for rec in raw_recs:
        kind = rec.get("kind")
        if kind == "pagebreak" and not rec.get("soft") and not str(rec.get("chapter_title") or "").strip():
            continue
        is_sep = kind == "section" and rec.get("role") == "scene_sep"
        if is_sep:
            if not cleaned:
                continue
            prev = cleaned[-1]
            if prev.get("kind") == "image":
                continue
            if prev.get("kind") == "section" and prev.get("role") == "scene_sep":
                continue
        elif kind == "image":
            if cleaned and cleaned[-1].get("kind") == "section" and cleaned[-1].get("role") == "scene_sep":
                cleaned.pop()
        cleaned.append(rec)

    while cleaned and cleaned[-1].get("kind") == "section" and cleaned[-1].get("role") == "scene_sep":
        cleaned.pop()
    return cleaned


def make_node(
    node_id: str,
    title: str,
    node_type: str,
    records: list[dict[str, Any]],
) -> dict[str, Any]:
    recs = sanitize_records(records)
    chars = sum(
        len((r.get("text") or "").strip())
        for r in recs
        if r.get("kind") in ("speech", "narration", "text")
    )
    return {
        "node_id": node_id,
        "title": title,
        "node_type": node_type,
        "records": recs,
        "char_count": chars,
    }


def db_replace_with_retry(db: Any, **kwargs: Any) -> None:
    """Call `db.replace_book(**kwargs)` with backoff on sqlite lock."""
    for attempt in range(6):
        try:
            db.replace_book(**kwargs)
            return
        except sqlite3.OperationalError as exc:
            if "locked" in str(exc).lower() and attempt < 5:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise
