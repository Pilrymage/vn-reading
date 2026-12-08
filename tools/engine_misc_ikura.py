#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Ikura GDL engine (Kana ~Imouto~ re-release) — ISF script decoder.

Facts come from two public implementations, then verified against this install:

* `cssxsh/galgame-script-tool` `IkuraScriptTool/IkuraScript.cs` (script layout +
  the "SECRETFILTER100a" envelope) and `IkuraSecret.cs` (the two-stage XOR
  cipher driven by a 0x800-byte secret table).
* GARbro `ArcFormats/Ikura` (same engine family).

The secret table sits in the game exe: it is found by scanning for the marker
`UOB0` (u32 0x30424F55) followed by 0x800 bytes that are all in '0'..'Z'.
Both KANACHS.EXE and KANAOKA.EXE of this install carry it at 0x96A28.

ISF layout after the envelope is stripped and the version transform undone:

    u32 code_offset ; u16 version ; u8 key ; u8 unused
    (code_offset-8)/4 * i32   label -> byte offset from code_offset
    code: repeated { u8 op ; u8 size, or 0x80|hi, lo }
          size includes the 2/3-byte header, so payload = size-2 (or size-3)

Text lives in op 0x2B (PM) / 0x2C (PMP); payload after a 6-byte prefix is
`0xFF` (no voice) or `0x13 <voice name> 0x00`, then a NUL-terminated string.
After the Chinese patch the string is GBK; the speaker name is part of the
string ("加　奈：「……」").
"""
from __future__ import annotations

import struct

MARKER = b"UOB0"  # u32 0x30424F55, little endian
SECRET_LEN = 0x800

HEX_ENCODE_MAP = b"G5FXIL094MPRKWCJ3OEBVA7HQ2SU8Y6TZ1ND"
HEX_TABLE = bytes([
    0x06, 0x21, 0x19, 0x10, 0x08, 0x01, 0x1E, 0x16, 0x1C, 0x07, 0x15, 0x13, 0x0E, 0x23, 0x12, 0x02,
    0x00, 0x17, 0x04, 0x0F, 0x0C, 0x05, 0x09, 0x22, 0x11, 0x0A, 0x18, 0x0B, 0x1A, 0x1F, 0x1B, 0x14,
    0x0D, 0x03, 0x1D, 0x20,
])
TEXT_OPS = {0x2B, 0x2C}


def _chr2hex(c: int) -> int:
    if 0x30 <= c <= 0x39:
        return c - 0x30
    if 0x61 <= c <= 0x7A:
        return c - 0x61 + 10
    if 0x41 <= c <= 0x5A:
        return c - 0x41 + 10
    return 0


def _hex_code(c: int) -> int:
    return HEX_TABLE[_chr2hex(c)]


def _encode_hex(sym: int) -> int:
    s = sym - 256 if sym > 127 else sym
    return HEX_ENCODE_MAP[(s % 36 + 36) % 36]


def find_secret(exe_bytes: bytes) -> bytes:
    start = 0
    while True:
        i = exe_bytes.find(MARKER, start)
        if i < 0:
            raise ValueError("Ikura secret marker UOB0 not found")
        chunk = exe_bytes[i:i + SECRET_LEN]
        if len(chunk) == SECRET_LEN and all(0x30 <= b <= 0x5A for b in chunk):
            return chunk
        start = i + 1


def _make_key(secret: bytes) -> bytearray:
    length = 0
    for i in range(2):
        v = (_hex_code(secret[0x500 + i]) - _hex_code(secret[0x100 + i])) & 0xFF
        length |= _chr2hex(_encode_hex(v)) << ((1 - i) * 4)
    key = bytearray(length)
    for i in range(length):
        v = (_hex_code(secret[0x510 + i]) - _hex_code(secret[0x110 + i])) & 0xFF
        key[i] = _encode_hex(v)
    return key


def handle(data: bytes, secret: bytes) -> bytes:
    """In-place symmetric cipher used both for encrypt and decrypt."""
    key = _make_key(secret)
    out = bytearray(data)
    for i in range(len(out)):
        if i % len(key) == 0:
            p = (i // len(key) & 0x3F) * 0x10
            for j in range(len(key)):
                key[j] = _encode_hex((_hex_code(key[j]) + _hex_code(secret[p + j])) & 0xFF)
        out[i] ^= key[i % len(key)]
    return bytes(out)


def decrypt_isf(raw: bytes, secret: bytes) -> bytes:
    if raw[-16:] == b"SECRETFILTER100a":
        raw = handle(raw[:-16], secret)
    off, ver, key = struct.unpack_from("<IHB", raw, 0)
    body = bytearray(raw)
    if ver == 0x9795:
        for i in range(8, len(body)):
            body[i] = ((body[i] >> 2) | (body[i] << 6)) & 0xFF
    elif ver == 0xD197:
        for i in range(8, len(body)):
            body[i] = (~body[i]) & 0xFF
    elif ver == 0xCE89:
        for i in range(8, len(body)):
            body[i] ^= key
    return bytes(body)


def commands(body: bytes) -> list[tuple[int, bytes]]:
    if len(body) < 8:
        return []
    off = struct.unpack_from("<I", body, 0)[0]
    if not (8 <= off < len(body)):
        return []
    pos = off
    out: list[tuple[int, bytes]] = []
    n = len(body)
    while pos + 2 <= n:
        ins = body[pos]
        size = body[pos + 1]
        if size > 0x7F:
            if pos + 3 > n:
                break
            size = ((size & 0x7F) << 8) | body[pos + 2]
            hdr = 3
        else:
            hdr = 2
        size -= hdr
        if size < 0:
            break
        out.append((ins, body[pos + hdr:pos + hdr + size]))
        pos += hdr + size
        if ins == 1 and all(b == 0 for b in body[pos:]):
            break
    return out


def text_lines(body: bytes) -> list[tuple[str, str]]:
    """-> [(voice, text)] for every PM / PMP command with a readable string."""
    out: list[tuple[str, str]] = []
    for ins, pay in commands(body):
        if ins not in TEXT_OPS or len(pay) < 8:
            continue
        if pay[:6] != b"\x00\x08\x0b\x00\x00\x80":
            continue
        q = pay[6:]
        voice = ""
        if q[:1] == b"\x13":
            z = q.find(b"\x00")
            if z < 0:
                continue
            voice = q[1:z].decode("ascii", "replace")
            q = q[z + 1:]
        elif q[:1] == b"\xff":
            q = q[1:]
        else:
            continue
        z = q.find(b"\x00")
        chunk = q[:z] if z >= 0 else q
        if not chunk:
            continue
        out.append((voice, chunk.decode("gbk", "ignore")))
    return out
