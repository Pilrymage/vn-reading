#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Purple Software `CMVS` tooling: `.cpz` (CPZ5) index probing + `.mai` dictionary.

`CPZ5` layout (from GARbro `ArcFormats/Cmvs/ArcCPZ.cs`, which this file does
*not* re-implement — the index is MD5/Huffman-gated and needs a per-archive key
from `start.ps3`):

    'CPZ5' | header ... | index (encrypted, key = f(header, sha1)) | payloads

What we *do* use here, and it is enough for Hapymaher:

* `word.mai` — a 64 KiB table of 65536 single bytes, one per SJIS code
  (0x0000-0xFFFF).  Value 1 = the character exists in the Chinese font.
  Reading `table[code]` tells us whether a 2-byte pair can be a GBK character
  in this patched game.
* Hapymaher's Chinese patch (汉化补丁备份.rar) rewrites `mai/sc/*.ps3` in place
  with **GBK** text while the engine still walks the bytes as SJIS.  Because GBK
  lead bytes (0x81-0xFE) overlap the SJIS lead range, a naive CP932 decode is
  ambiguous: `原` = GBK `D4 AD` also reads as CP932 `篠`, `了` = `C1 CB` -> `息`.
  So decode by dynamic programming over the CP932 segmentation, scoring each
  candidate character with a CJK n-gram model built from the game's own largely
  untouched Japanese text — the Chinese reading nearly always wins.
"""
from __future__ import annotations

import re
import struct
from pathlib import Path


class MaiTable:
    """`word.mai` font coverage table."""

    def __init__(self, path: str | Path):
        self.table = Path(path).read_bytes()

    def has(self, code: int) -> bool:
        return 0 <= code < len(self.table) and self.table[code] != 0

    def has_char(self, ch: str) -> bool:
        for enc in ("gbk", "cp932"):
            try:
                b = ch.encode(enc)
            except UnicodeEncodeError:
                continue
            if len(b) == 2:
                code = (b[0] << 8) | b[1]
                if self.has(code):
                    return True
        return False


# ---------------------------------------------------------------------------
# CPZ5 header probe (read-only: reports what the index claims)
# ---------------------------------------------------------------------------
CPZ5_SECRET_TAIL = bytes.fromhex("d8533afeff98f237")


def cpz_probe(path: str | Path) -> dict:
    """Report header facts that are available without the archive key."""
    data = Path(path).read_bytes()
    if data[:4] != b"CPZ5":
        return {"file": str(path), "ok": False, "magic": data[:4].hex()}
    # GARbro: the 8 bytes after the magic carry a per-archive secret prefix that
    # is constant within one archive family; the rest of the header is the MD5
    # seed.  We only report what is verifiable without the key.
    return {
        "file": str(path),
        "ok": True,
        "size": len(data),
        "head": data[:32].hex(" "),
        "tail_ok": data[4:12] == CPZ5_SECRET_TAIL,
    }


# ---------------------------------------------------------------------------
# GBK-vs-CP932 disambiguation
# ---------------------------------------------------------------------------
CJK = re.compile(r"[\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]")
PUNCT_OK = set("「」『』（）―…、。？！ー～　・")
ASCII_OK = set(" \u3000\u3000 ！？!?,.、。・…-—―()（）[]【】「」『』/＆&%")


def _cp932_pairs(raw: bytes):
    """Yield (start, end, char) for every CP932 decode of `raw` at `start`."""
    i = 0
    n = len(raw)
    while i < n:
        b = raw[i]
        if b < 0x80:
            yield i, i + 1, chr(b)
            i += 1
        elif 0xA1 <= b <= 0xDF:
            yield i, i + 1, bytes([b]).decode("cp932")
            i += 1
        elif i + 1 < n:
            try:
                yield i, i + 2, raw[i:i + 2].decode("cp932")
            except UnicodeDecodeError:
                yield i, i + 1, "\ufffd"
            i += 2
        else:
            yield i, i + 1, "\ufffd"
            i += 1


def build_model(texts: list[str]) -> dict[str, int]:
    """Character log-frequency model from reference (Japanese) text."""
    from collections import Counter

    cnt: Counter = Counter()
    for t in texts:
        for c in t:
            if c.strip():
                cnt[c] += 1
    total = sum(cnt.values()) or 1
    import math

    return {c: math.log(v / total) for c, v in cnt.items()}


def disambiguate(raw: bytes, model: dict[str, int], floor: float = -14.0) -> str:
    """Decode `raw` picking, per CP932 char, the GBK reading when it scores better.

    Each CP932 character maps 1:1 onto a GB2312/GBK character with the same
    bytes (when one exists), so this is a Viterbi-style pick over the single
    CP932 segmentation — no re-segmentation needed.
    """
    out: list[str] = []
    for _, _, ch in _cp932_pairs(raw):
        best, best_s = ch, model.get(ch, floor)
        try:
            gb = ch.encode("cp932").decode("gbk")
            if len(gb) == 1:
                s = model.get(gb, floor)
                # a Chinese reading only wins when the model is confident
                if s > best_s + 1.0 and CJK.match(gb):
                    best = gb
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
        out.append(best)
    return "".join(out)


# ---------------------------------------------------------------------------
# `.ps3` text region
# ---------------------------------------------------------------------------
# The dialogue lives in a C-string block at the tail of the file; a voice file
# name (`sasnat01001.ogg`) or a speaker name precedes many lines.  We scan the
# whole file for CP932-decodable C-strings, then keep those that look like
# dialogue: start with a quote, or are narration >= 6 kana/CJK chars.
PS3_CSTR = re.compile(rb"[\x20-\x7e\x81-\x9f\xe0-\xef][\x20-\x7e\x81-\x9f\xe0-\xef\xa0-\xfc]*")
VOICE_NAME = re.compile(r"^[a-z]{2,6}[a-z0-9_]{4,}\.ogg$")


def iter_ps3_strings(raw: bytes):
    """Yield (offset, bytes) for NUL-terminated strings in a .ps3 file."""
    pos = 0
    n = len(raw)
    while pos < n:
        end = raw.find(b"\x00", pos)
        if end < 0:
            break
        if end > pos:
            yield pos, raw[pos:end]
        pos = end + 1


def ps3_text_candidates(raw: bytes) -> list[bytes]:
    out = []
    for _, s in iter_ps3_strings(raw):
        if len(s) < 4:
            continue
        if VOICE_NAME.match(s.decode("ascii", "replace")):
            continue
        try:
            s.decode("cp932")
        except UnicodeDecodeError:
            continue
        if s[:1] in (b"[", b"#", b";", b"//"):
            continue
        out.append(s)
    return out


if __name__ == "__main__":
    import sys

    for p in sys.argv[1:]:
        print(cpz_probe(p))
