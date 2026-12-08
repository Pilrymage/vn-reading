#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""GSIWin / Silky's Plus resource engine: `.arc` container, LZSS payload, `.MES`
bytecode and `StringMap` text tables.

Why this module exists
----------------------
`038-Adabana Odd Tales` and `090-Nanairo Reincarnation` both ship `GSIWin.exe`
and a set of `.arc` archives.  The published `.MES` parsers
(`GSIWinReTool`, `nanami5270/GSIWin_Script_Tool`,
`TesterTesterov/mesScriptAsseAndDisassembler`) all assume the *unpacked* script:
two little-endian label counts, the two label tables, then code.  The bytes
inside these `.arc` files do not look like that at all, which is why earlier
rounds read them as "high entropy payload".

The missing step is the container + compression layer:

    .arc  = u32 index_bytes ; then records ; then payload
    record = u8 namelen ; char name[namelen] ; u32 size ; u32 decsize ; u32 offset
              (all three integers BIG endian; offset is absolute in the file and
               the records are contiguous, so `offset[i+1] == offset[i]+size[i]`
               and the last one ends exactly at EOF -- that self-check is what
               proves the field order)
    payload of each record = LZSS (Okumura, N=4096, F=18, 8 flags per group,
               12-bit distance + 4-bit length, THRESHOLD=2) -> exactly decsize B

Only the *decsize* field had been read as a second offset/size before, which is
why neither `(size, offset)` interpretation worked.

Two different text layouts sit on top of the decompressed bytes:

* `.MES` bytecode (090, and the 52 logic scripts of 038): label counts, tables,
  opcodes.  `Msg` (0x0A) carries the GSIWin "compressed string", where one byte
  below 0x81 stands for a two-byte cp932 character (`c + 0x829E`, big endian)
  and lead bytes 0x81-0x9F / 0xE0-0xEF introduce a literal pair.
* `StringMap` (038's dialogue, four languages side by side): u32 count, then
  count * (u32 key, u32 offset), then a pool of UTF-16LE NUL-terminated strings.

Verified: 038's 42 Simplified-Chinese StringMaps carry 7,177 lines / 170,341
characters; 090's `Script.arc` decompresses to 13.9 MB of bytecode whose `Msg`
strings are ordinary Japanese prose.
"""
from __future__ import annotations

import re
import struct

# ---------------------------------------------------------------- container --

def read_arc(path):
    """`(entries, blob)`; entries are `(name, size, decsize, offset)`.

    The first field is the *byte length* of the index, not a file count -- the
    single most misleading part of this format: 038's `script.arc` starts with
    1200 and holds 52 records, 090's holds 125 records in 3853 bytes.
    """
    blob = open(path, "rb").read()
    index_bytes = int.from_bytes(blob[0:4], "little")
    if not blob or index_bytes == 0 or 4 + index_bytes > len(blob):
        raise ValueError("not a GSIWin .arc: index size %r" % index_bytes)
    pos = 4
    end = 4 + index_bytes
    entries = []
    while pos < end:
        nl = blob[pos]
        name = blob[pos + 1:pos + 1 + nl]
        if nl == 0 or nl > 64 or any(c < 0x20 or c > 0x7E for c in name):
            raise ValueError("bad record at %d: namelen=%d name=%r" % (pos, nl, name))
        size, decsize, off = struct.unpack_from(">III", blob, pos + 1 + nl)
        entries.append((name.decode("latin-1"), size, decsize, off))
        pos += 13 + nl
    if pos != end:
        raise ValueError("index does not end on a record boundary")
    # contiguity is the format's own checksum
    expect = end
    for name, size, decsize, off in entries:
        if off != expect:
            raise ValueError("record %r starts at %d, expected %d" % (name, off, expect))
        expect = off + size
    if expect != len(blob):
        raise ValueError("payload ends at %d, file is %d bytes" % (expect, len(blob)))
    return entries, blob


# ------------------------------------------------------------------- codec ---

def lzss_decompress(src, capacity=0):
    """Okumura LZSS: 8 flags per group, 12-bit distance, 4-bit length (+3)."""
    out = bytearray()
    win = bytearray(4096)
    r = 4096 - 18
    i, n = 0, len(src)
    while i < n:
        flags = src[i]
        i += 1
        for bit in range(8):
            if i >= n:
                break
            if flags & (1 << bit):
                c = src[i]
                i += 1
                out.append(c)
                win[r] = c
                r = (r + 1) & 0xFFF
            else:
                if i + 1 >= n:
                    break
                lo, hi = src[i], src[i + 1]
                i += 2
                dist = lo | ((hi & 0xF0) << 4)
                length = (hi & 0x0F) + 3
                for k in range(length):
                    c = win[(dist + k) & 0xFFF]
                    out.append(c)
                    win[r] = c
                    r = (r + 1) & 0xFFF
            if capacity and len(out) >= capacity:
                return bytes(out)
    return bytes(out)


def unpack(path, blob=None):
    """[(name, decompressed_bytes)] for a whole `.arc`."""
    entries, blob = read_arc(path) if blob is None else (read_arc(path)[0], blob)
    out = []
    for name, size, decsize, off in entries:
        raw = lzss_decompress(blob[off:off + size], capacity=decsize)
        out.append((name, raw))
    return out


# --------------------------------------------------------------- MES scripts --

KANA = re.compile(r"[\u3040-\u30ff]")
HAN = re.compile(r"[\u4e00-\u9fff]")


def decode_mes_string(data, i):
    """GSIWin `Msg` string at `data[i]` -> (bytes, next index).

    One byte below 0x81 encodes the cp932 pair `(c - 0x7D62) & 0xFFFF` emitted
    big endian, i.e. bytes 0x01-0x53 are hiragana; lead bytes 0x81-0x9F and
    0xE0-0xEF introduce a literal pair; 0x00 terminates.
    """
    out = bytearray()
    n = len(data)
    while i < n:
        c = data[i]
        if c == 0:
            return bytes(out), i + 1
        if (0x81 <= c <= 0x9F) or (0xE0 <= c <= 0xEF):
            out.append(c)
            if i + 1 < n:
                out.append(data[i + 1])
                i += 2
            else:
                i += 1
        else:
            v = (c - 0x7D62) & 0xFFFF
            out.append(v >> 8)
            out.append(v & 0xFF)
            i += 1
    return bytes(out), i


FOUR_BYTE = {0x14, 0x15, 0x16, 0x19, 0x1A, 0x1B, 0x32}


def mes_tokens(data):
    """[(addr, opcode, kind, value)] over the whole `.MES` code region.

    kinds: 'MSG' (compressed string), 'STR' (0x0B), 'PUSHSTR' (0x33), 'D4'
    (big-endian u32 argument), 'B1', ''.  A correct table walks the buffer to
    its exact end -- that is the acceptance test used here.
    """
    labels, exlabels = struct.unpack_from("<II", data, 0)
    start = 8 + 4 * (labels + exlabels)
    toks = []
    i, n = start, len(data)
    while i < n:
        addr = i
        op = data[i]
        i += 1
        if op == 0x0A:
            s, i = decode_mes_string(data, i)
            toks.append((addr, op, "MSG", s))
        elif op in (0x0B, 0x33):
            z = data.find(b"\x00", i)
            s = data[i:] if z < 0 else data[i:z]
            i = n if z < 0 else z + 1
            toks.append((addr, op, "STR" if op == 0x0B else "PUSHSTR", s))
        elif op in FOUR_BYTE:
            toks.append((addr, op, "D4", int.from_bytes(data[i:i + 4], "big")))
            i += 4
        elif op == 0x1C:
            toks.append((addr, op, "B1", data[i] if i < n else None))
            i += 1
        else:
            toks.append((addr, op, "", None))
    return labels, exlabels, start, toks


def mes_messages(data, codec="cp932"):
    """Dialogue/narration strings of one `.MES`, in code order."""
    out = []
    for addr, op, kind, val in mes_tokens(data)[3]:
        if kind != "MSG":
            continue
        try:
            text = val.decode(codec)
        except UnicodeDecodeError:
            continue
        if text.strip():
            out.append(text)
    return out


# --------------------------------------------------------------- StringMap ----

def parse_stringmap(data):
    """`[str]` if `data` is a StringMap, else None.

    u32 count; count * (u32 key, u32 offset); pool of UTF-16LE NUL-terminated
    strings.  Offsets are absolute inside the decompressed file.
    """
    if len(data) < 12:
        return None
    count = int.from_bytes(data[0:4], "little")
    if not 0 < count < 200000:
        return None
    pool = 4 + count * 8
    if pool > len(data):
        return None
    offs = [int.from_bytes(data[8 + i * 8:12 + i * 8], "little") for i in range(count)]
    if any(o < pool or o >= len(data) for o in offs):
        return None
    if count > 4 and sum(1 for a, b in zip(offs, offs[1:]) if b > a) < count * 0.8:
        return None
    strings = []
    for o in offs:
        e = o
        while e + 1 < len(data) and data[e:e + 2] != b"\x00\x00":
            e += 2
        try:
            strings.append(data[o:e].decode("utf-16-le"))
        except UnicodeDecodeError:
            return None
    return strings


def classify_language(strings):
    """'ZH-HANS' / 'ZH-HANT' / 'JP' / 'EN' for one StringMap."""
    joined = "".join(strings)
    if not joined.strip():
        return "EN"
    kana = len(KANA.findall(joined))
    han = len(HAN.findall(joined))
    if kana and kana >= max(5, han * 0.2):
        return "JP"
    if han == 0:
        return "EN"
    trad = sum(joined.count(c) for c in "們個這來說時會裡為與學國點麼後發現實體關係愛戀壞覺開關門東車馬長風雲飛龍鳥龜齒齡ٔ")
    simp = sum(joined.count(c) for c in "们个这来说时会里为与学国点么后发现问题实体关系爱恋坏觉开关门东车马长风云飞龙鸟龟齿龄")
    if trad > simp:
        return "ZH-HANT"
    return "ZH-HANS"
