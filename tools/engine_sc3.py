#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""MAGES / 5pb. "SC3" engine text: `.msb` message banks + `FONT_.bin` glyph table.

The two titles in this package (``036-Robotics;Notes``, ``022-Chaos;Child``) store
their prose as **glyph codes**, not as an encoding.  The chain, verified byte by
byte on the retail data:

``FONT_.bin`` -- the glyph table (``FNTB``)
------------------------------------------
::

    +0x00  char[4] "FNTB"
    +0x04  u32     count                  (4203 in RNE: 8 + count*24 == file size)
    +0x08  rec[count], 24 bytes each:
             +0x00 u32  unicode codepoint of the glyph
             +0x04 u32  x in the atlas (multiples of 24)
             +0x08 u32  y in the atlas (multiples of 24)
             +0x0C u32  glyph width in pixels (11..24)
             +0x10 u32  glyph height (24)
             +0x14 u32  atlas page / size class (1..10)

Records are ordered by codepoint, and **the position in this array is the glyph
number the script uses**.  So ``unicode = rec[code & 0x7FFF][0]``.  The high bit
of the code is just a flag (all CJK glyphs carry it); ``0xFF`` as a lone byte is
a separator, not a code.

``*.msb`` -- one message bank per ``*.scx`` script
------------------------------------------------
::

    +0x00  char[4] "MES\0"
    +0x04  u32     version (1)
    +0x08  u32     count
    +0x0C  u32     data_offset
    +0x10  rec[count], 8 bytes each:  u32 id (= index*100), u32 end
             ``end`` is a *cumulative* offset into the text block that includes
             the trailing 0xFF of that message; message i therefore spans
             ``text[rec[i-1].end : rec[i].end - 1]``.  Verified: rec[1].end ==
             9 for a 4-glyph message, and ``count*8 + 0x10 == data_offset``.

Message payload grammar
-----------------------
A byte >= 0x80 starts a 2-byte glyph code; a byte < 0x80 is a one-byte opcode::

    0x01 <glyphs> 0x02   speaker-name block (the name is itself glyph codes:
                         ``88e7 8b78`` -> "海翔", ``aa82`` -> "秋穂")
    0x03                 end of message
    0x09 0x0A 0x0B 0x1E  rare inline control (drop)

Everything outside those blocks is display text.

Why the earlier round saw mojibake
----------------------------------
``022``'s localisation patch does not touch the scripts; both titles render text
by looking the glyph number up in the *font* that ships next to it.  Decoding the
bytes as cp932/GBK can therefore never work: they are indices, and the same
indices painted with the TW font (`036`) read as Chinese while the very same
game's `s01.cpk` (painted with the ASCII font) reads as English.  Once the index
table is read out of ``FONT_.bin`` the text falls out with no cryptography at all.
"""
from __future__ import annotations

import struct
from pathlib import Path

CTL_NAME_START = 0x01
CTL_NAME_END = 0x02
CTL_END = 0x03
CTL_IGNORE = {0x09, 0x0A, 0x0B, 0x1E, 0x0C, 0x0D, 0x1F}


class FontTable:
    """``FNTB`` glyph table: glyph number -> unicode codepoint."""

    def __init__(self, data: bytes):
        if data[:4] != b"FNTB":
            raise ValueError("not an FNTB table")
        (self.count,) = struct.unpack_from("<I", data, 4)
        if 8 + self.count * 24 > len(data):
            raise ValueError(f"FNTB truncated: {self.count} recs vs {len(data)}B")
        self.uni = [
            struct.unpack_from("<I", data, 8 + i * 24)[0] for i in range(self.count)
        ]
        self.metrics = [
            struct.unpack_from("<6I", data, 8 + i * 24) for i in range(self.count)
        ]

    @classmethod
    def load(cls, path: str | Path) -> "FontTable":
        return cls(Path(path).read_bytes())

    def char(self, code: int) -> str | None:
        k = code & 0x7FFF
        if k >= self.count:
            return None
        cp = self.uni[k]
        return chr(cp) if 0 < cp < 0x110000 else None


def tokenize(raw: bytes):
    """Yield ("char", str) / ("ctl", int) / ("bad", code) tokens."""
    i, n = 0, len(raw)
    while i < n:
        b = raw[i]
        if b >= 0x80:
            if i + 1 >= n:
                yield ("bad", b)
                i += 1
                continue
            yield ("code", (b << 8) | raw[i + 1])
            i += 2
        else:
            yield ("ctl", b)
            i += 1


def decode_message(raw: bytes, font: FontTable) -> tuple[str, str, list[int]]:
    """(speaker, text, stray_controls) for one message payload."""
    toks = list(tokenize(raw))
    name: list[str] = []
    body: list[str] = []
    stray: list[int] = []
    state = "pre"          # pre -> name -> post
    for kind, val in toks:
        if kind == "ctl":
            if val == CTL_NAME_START and state == "pre":
                state = "name"
            elif val == CTL_NAME_END and state in ("name", "pre"):
                state = "post"
            elif val == CTL_END:
                break
            elif val in CTL_IGNORE:
                continue
            else:
                stray.append(val)
        elif kind == "code":
            ch = font.char(val)
            if ch is None:
                continue
            if state == "name":
                name.append(ch)
            else:
                body.append(ch)
        else:
            pass
    return "".join(name).strip(), "".join(body).strip(), stray


def parse_msb(path: str | Path, font: FontTable) -> list[dict]:
    """All messages of one ``.msb`` in index order."""
    blob = Path(path).read_bytes()
    if blob[:4] != b"MES\0":
        return []
    version, count, data_off = struct.unpack_from("<III", blob, 4)
    if 0x10 + count * 8 > len(blob) or data_off > len(blob):
        return []
    ends = [struct.unpack_from("<II", blob, 0x10 + i * 8) for i in range(count)]
    out: list[dict] = []
    prev = 0
    for i, (msg_id, end) in enumerate(ends):
        if end < prev or data_off + end > len(blob):
            prev = max(prev, end)
            continue
        raw = blob[data_off + prev:data_off + end - 1]
        prev = end
        speaker, text, stray = decode_message(raw, font)
        out.append({"i": i, "id": msg_id, "speaker": speaker, "text": text,
                    "stray": stray})
    return out


def find_msb_in_dir(directory: str | Path) -> list[Path]:
    return sorted(Path(directory).glob("*.msb"))


if __name__ == "__main__":
    import sys

    font = FontTable.load(sys.argv[1])
    print(f"FNTB glyphs={font.count} "
          f"first={font.uni[:6]} last={[hex(u) for u in font.uni[-4:]]}")
    for p in sys.argv[2:]:
        msgs = parse_msb(p, font)
        print(f"== {p} messages={len(msgs)}")
        for m in msgs[:8]:
            print(f"   [{m['i']:3d}] {m['speaker']!r:12} {m['text'][:60]!r}")
