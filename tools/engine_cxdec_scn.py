#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""KiriKiriZ `.scn` (compiled KAG, PSB container) — recover the text.

What we established on disk (see data/engine_trials/kirikiri2.json):

* the XP3 *content layer* of 9-nine / ATRI is **not** CXDEC encrypted
  (`xp3brute inspect` -> `plain=true`); `read_entry()` yields the stored bytes
* the `.scn` payload itself is masked with **one constant byte per file**:
  `raw[0] ^ 'P'` == `raw[1] ^ 'S'` == `raw[2] ^ 'B'` == the key, and the
  unmasked header is `PSB\\0` + u32 version (3).  34/34 ATRI and 44/49 9-nine
  files satisfy this exactly; the rest carry a small wrapper prefix.
* inside PSB the script text lives in the string-data area as UTF-8 / CP932 /
  UTF-16LE depending on the build; we sniff all three and keep whichever
  yields the most CJK.
"""
from __future__ import annotations

import re
import struct

PSB_MAGIC = b"PSB\x00"

_KANA = re.compile(r"[\u3040-\u30ff]")
_CJK = re.compile(r"[\u3400-\u9fff]")
# KAG / engine markup that must not reach the book
_TAG = re.compile(r"\[[^\[\]]{0,120}\]")
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def unmask(raw: bytes) -> tuple[bytes, int] | None:
    """Recover the per-file constant XOR mask from the PSB magic."""
    if len(raw) < 8:
        return None
    key = raw[0] ^ PSB_MAGIC[0]
    for i in (1, 2, 3):
        if raw[i] ^ key != PSB_MAGIC[i]:
            return None
    plain = bytes(b ^ key for b in raw)
    ver = struct.unpack_from("<I", plain, 4)[0]
    if ver > 0x20:
        return None
    return plain, key


# ---------------------------------------------------------------- PSB header
def psb_header(plain: bytes) -> dict:
    """Best-effort PSB v3 header (11 u32 = 44 bytes, offsetNames often == 0x2c)."""
    out: dict = {"size": len(plain)}
    if plain[:4] != PSB_MAGIC:
        return out
    hdr = [struct.unpack_from("<I", plain, 4 + 4 * i)[0] for i in range(9)]
    names = [
        "version",
        "offset_names",
        "offset_strings",
        "offset_strings_data",
        "offset_chunks",
        "offset_entries",
        "offset_chunk_offsets",
        "offset_chunk_lengths",
        "offset_chunk_data",
    ]
    out.update(dict(zip(names, hdr)))
    return out


# ---------------------------------------------------------------- string scan
def _utf8_runs(buf: bytes) -> list[str]:
    out = []
    for m in re.finditer(rb"(?:[\xe3-\xe9][\x80-\xbf]{2}|[\x20-\x7e]){4,}", buf):
        try:
            s = m.group().decode("utf-8")
        except UnicodeDecodeError:
            continue
        out.append(s)
    return out


def _cp932_runs(buf: bytes) -> list[str]:
    out = []
    for m in re.finditer(rb"(?:[\x81-\x9f\xe0-\xef][\x40-\xfc]|[\x20-\x7e]){4,}", buf):
        try:
            s = m.group().decode("cp932")
        except UnicodeDecodeError:
            continue
        out.append(s)
    return out


def _utf16_runs(buf: bytes) -> list[str]:
    out = []
    text = buf.decode("utf-16-le", "ignore")
    for m in re.finditer(r"[^\x00-\x1f]{4,}", text):
        out.append(m.group())
    return out


def candidate_strings(plain: bytes) -> dict[str, list[str]]:
    return {
        "utf-8": _utf8_runs(plain),
        "cp932": _cp932_runs(plain),
        "utf-16-le": _utf16_runs(plain),
    }


def cjk_score(strings: list[str]) -> int:
    return sum(len(_CJK.findall(s)) for s in strings)


def best_encoding(plain: bytes) -> tuple[str, list[str], dict[str, int]]:
    cands = candidate_strings(plain)
    scores = {k: cjk_score(v) for k, v in cands.items()}
    enc = max(scores, key=lambda k: scores[k])
    return enc, cands[enc], scores


def clean(text: str) -> str:
    text = _TAG.sub("", text)
    text = _CTRL.sub("", text)
    return text.replace("\u3000", " ").strip()
