#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""MAGES. engine (5pb. / MAGES.) archive + script reader.

Two formats are handled here.

MPK (v2) archive
    magic  "MPK\\0", then u32 version = 0x200, then u32 entry count.
    From offset 0x40 the entry table starts, stride 0x100 bytes:
        +0x00 u32 always 0
        +0x04 u32 index
        +0x08 u32 absolute file offset of the data
        +0x0C u32 0
        +0x10 u32 size
        +0x14 u32 0
        +0x18 u32 size again (duplicate; decompressed size)
        +0x1C u32 0
        +0x20 char[0x40] NUL padded name
        +0x60 .. rest zero
    (The header at 0x08..0x0C of the file also holds the entry count, so a
    v2 MPK with `count` entries has its table at 0x40 + i*0x100.)

MPKUP patch archive
    magic "MUP\\0", then u32 header size 0x1048, then u32 count,
    then u32 total size, then a NUL terminated target path ("\\USRDIR\\x.mpk"),
    then `count` NUL separated names. Payload follows the name block.

SC3 script  (".scx")
    magic  "SC3\\0"
    u32    offset of string offset-table
    u32    end of string offset-table  (== start of string heap)
    u32    code section size? (unused here)
    u32    entry point / label count
    ...    bytecode
    The string offset table is a plain array of u32 absolute file offsets;
    every string runs from its own offset to the next one (heap order).

Strings are arrays of 16-bit big-endian "character codes" that index the
game's charset (`resources/<game>_charset.utf8` from CommitteeOfZero's
sc3tools).  Codes >= 0x8000 are control tokens, not characters.
"""
from __future__ import annotations

import struct
from pathlib import Path

HERE = Path(__file__).resolve().parent
RES = HERE / "mages_res"

# ---------------------------------------------------------------- charset ----

_CHARSET_CACHE: dict[str, list[str]] = {}
_COMPOUND_CACHE: dict[str, dict[int, str]] = {}


def load_charset(game: str) -> list[str]:
    """Load the charset for `game` (cc / rn / cclcc / rnd / sg0 ...)."""
    if game in _CHARSET_CACHE:
        return _CHARSET_CACHE[game]
    p = RES / f"{game}_charset.utf8"
    if not p.exists():
        raise FileNotFoundError(f"charset for {game!r} missing: {p}")
    cs = list(p.read_text(encoding="utf-8"))
    _CHARSET_CACHE[game] = cs
    return cs


def load_compound(game: str) -> dict[int, str]:
    """Parse `[E020]=ー` style PUA compound character map."""
    if game in _COMPOUND_CACHE:
        return _COMPOUND_CACHE[game]
    p = RES / f"{game}_compound_chars.map"
    out: dict[int, str] = {}
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line.startswith("[") or "]=" not in line:
                continue
            rng, val = line[1:].split("]=", 1)
            # value may itself be space padded; keep it verbatim
            if "-" in rng:
                a, b = rng.split("-")
                try:
                    for c in range(int(a, 16), int(b, 16) + 1):
                        out[c] = val
                except ValueError:
                    continue
            else:
                try:
                    out[int(rng, 16)] = val
                except ValueError:
                    continue
    _COMPOUND_CACHE[game] = out
    return out


# --------------------------------------------------------------------- mpk ----

def read_mpk(path: str | Path) -> list[tuple[str, int, int]]:
    """Return [(name, offset, size)] for a v2 MPK archive."""
    with open(path, "rb") as fh:
        head = fh.read(0x40)
        if head[:4] != b"MPK\0":
            raise ValueError(f"{path}: not an MPK (magic {head[:4]!r})")
        ver, count = struct.unpack_from("<II", head, 4)
        entries = []
        fh.seek(0x40)
        table = fh.read(count * 0x100)
        if len(table) < count * 0x100:
            raise ValueError(f"{path}: truncated entry table")
        prev = -1
        for i in range(count):
            e = i * 0x100
            off, size = struct.unpack_from("<II", table, e + 8)[0], struct.unpack_from("<I", table, e + 0x10)[0]
            raw = table[e + 0x20:e + 0x60]
            name = raw.split(b"\0")[0].decode("ascii", "replace")
            if off < prev or off == 0:
                raise ValueError(f"{path}: entry {i} bad offset {off}")
            prev = off
            entries.append((name, off, size))
        return entries


def read_mpkup(path: str | Path) -> list[tuple[str, bytes]]:
    """Return [(name, data)] for a .mpkup patch archive."""
    raw = Path(path).read_bytes()
    if raw[:4] != b"MUP\0":
        raise ValueError(f"{path}: not an MPKUP (magic {raw[:4]!r})")
    hdr, count, total = struct.unpack_from("<III", raw, 4)
    pos = 16
    end = raw.index(b"\0", pos)
    target = raw[pos:end].decode("utf-8", "replace")
    pos = end + 1
    names = []
    for _ in range(count):
        end = raw.index(b"\0", pos)
        names.append(raw[pos:end].decode("utf-8", "replace"))
        pos = end + 1
    body = raw[pos:pos + total]
    return target, names, body


# --------------------------------------------------------------------- sc3 ----

def sc3_strings(path: str | Path, game: str) -> list[str]:
    """Decode every string in an SC3 (.scx / .msb) script.

    Returns the strings in heap order with control tokens stripped.
    """
    raw = Path(path).read_bytes()
    if raw[:4] == b"SC3\0":
        idx_start, idx_end = struct.unpack_from("<II", raw, 4)
        entries = [struct.unpack_from("<I", raw, o)[0]
                   for o in range(idx_start, idx_end, 4)]
        eof = len(raw)
    elif raw[:4] == b"MES\0":
        _a, _b, idx_end = struct.unpack_from("<III", raw, 4)
        idx_start = 16
        entries = [struct.unpack_from("<II", raw, o)[1]
                   for o in range(idx_start, idx_end, 8)]
        eof = len(raw)
        raise NotImplementedError("MES/msb heap offsets need testing")
    else:
        raise ValueError(f"{path}: not SC3 (magic {raw[:4]!r})")

    charset = load_charset(game)
    compound = load_compound(game)
    out = []
    for i, start in enumerate(entries):
        end = entries[i + 1] if i + 1 < len(entries) else eof
        if end < start or end > eof:
            continue
        blk = raw[start:end]
        out.append(decode_sc3_string(blk, charset, compound))
    return out


def _expr_end(blk: bytes, i: int) -> int:
    """Skip an SC3 expression (sc3tools `Expr::parse`)."""
    n = len(blk)
    while i < n:
        b = blk[i]
        if b == 0x00:
            return i + 1
        if b >= 0x80:
            ln = (((b & 0xE0) - 0x80) // 0x20) + 1
            i += ln
        else:
            i += 2
    return n


def decode_sc3_string(blk: bytes, charset: list[str],
                      compound: dict[int, str], keep_breaks: bool = True) -> str:
    """Decode one SC3 string blob.

    Bytes >= 0x80 open a big-endian u16 character code; anything below 0x80
    (and 0xFF) is a one-byte control token.  The code indexes the game's
    charset (sc3tools `decode_char`).
    """
    buf: list[str] = []
    i = 0
    n = len(blk)
    while i < n:
        b = blk[i]
        if b >= 0x80:
            if i + 1 >= n:
                break
            code = (blk[i] << 8) | blk[i + 1]
            i += 2
            idx = code & 0x7FFF
            if idx >= len(charset):
                continue
            ch = charset[idx]
            if "\ue000" <= ch <= "\uf8ff":
                buf.append("[" + compound.get(idx, ch) + "]")
            else:
                buf.append(ch)
            continue
        i += 1
        if b == 0x00:
            if keep_breaks:
                buf.append("\n")
        elif b == 0x01:
            buf.append("\x01")                     # name start
        elif b == 0x02:
            buf.append("\x02")                     # line start
        elif b in (0x0C, 0x11, 0x12, 0x13):
            i += 2                                  # u16 argument
        elif b in (0x04, 0x15):
            i = _expr_end(blk, i)                   # expression
        elif b == 0xFF:
            break
    return "".join(buf)
