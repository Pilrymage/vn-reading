#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Reader for the encrypted Malie `LIBU` archives of 057-Dies Irae.

The scheme was recovered from `tools.dll` of the game (functions
0x10003D80/0x10003E20/0x100129D0/0x100120A0):

  * `tools.dll` links the Camellia reference tables (S-box tables at
    0x1001A3D0 and the six sigma constants at 0x1001B3D0), so each 16-byte
    block is Camellia-128-ECB.
  * The FMO_File stream object is allocated with calloc, zeroed, and only then
    passed to the key setup (0x100120A0, keybits=0x80, key=&obj[8]), so the
    key is 16 zero bytes.
  * Before decryption (and after encryption) every block's four little-endian
    dwords are rotated: ROL / ROR / ROL / ROR with
    cl = (block_index & 0xF) + 0x10.  The block index is taken from the byte
    position in the *whole file*, i.e. blocks are a global grid over the file
    and nested archives share it (verified: nested group headers decrypt to
    `LIBU` only with the global index).

Container layout (all little-endian):
    +0x00  "LIBU"
    +0x04  0x00010000
    +0x08  entry count
    +0x0C  0
    +0x10  entry[0]
    entry = 64-byte UTF-16LE name + u32 flags + u32 size + u32 offset + u32 pad
    payload bytes live at `offset` (absolute in the file), `size` bytes long.
    A payload may itself be a LIBU archive (the `event`, `bg`, `chara`, `mask`
    groups of picture.lib, `Thumbnail` of extra.lib, ...).
"""
from __future__ import annotations

import struct
import warnings

warnings.filterwarnings("ignore")

from cryptography.hazmat.primitives.ciphers import Cipher, modes
from cryptography.hazmat.primitives.ciphers import algorithms as _alg

try:  # cryptography >= 43 moved Camellia to `decrepit`
    _Camellia = _alg.Camellia
except AttributeError:  # pragma: no cover
    from cryptography.hazmat.decrepit.ciphers import algorithms as _dalg
    _Camellia = _dalg.Camellia

LIBU_KEY = bytes(16)
MAGIC = b"LIBU"
ENTRY_SIZE = 0x50


def _rot(dw: int, cl: int) -> int:
    cl &= 31
    inv = (32 - cl) & 31
    return ((dw << cl) | (dw >> inv)) & 0xFFFFFFFF


class LibU:
    """Random-access plaintext view of one encrypted LIBU file."""

    def __init__(self, path):
        self.path = str(path)
        self.f = open(self.path, "rb")
        self.f.seek(0, 2)
        self.size = self.f.tell()
        self._c = Cipher(_Camellia(LIBU_KEY), modes.ECB())

    def close(self):
        self.f.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # -- raw block decryption -----------------------------------------
    def read(self, off: int, size: int) -> bytes:
        if size <= 0:
            return b""
        first = off // 16
        last = (off + size + 15) // 16
        self.f.seek(first * 16)
        raw = self.f.read((last - first) * 16)
        out = bytearray()
        for k in range(len(raw) // 16):
            idx = first + k
            cl = (idx & 0xF) + 0x10
            a, b, c, e = struct.unpack_from("<4I", raw, k * 16)
            t = struct.pack("<4I", _rot(a, cl), _rot(b, (32 - cl) & 31),
                            _rot(c, cl), _rot(e, (32 - cl) & 31))
            d = self._c.decryptor()
            out += d.update(t) + d.finalize()
        rel = off - first * 16
        return bytes(out[rel:rel + size])

    # -- directory ----------------------------------------------------
    def header(self, off: int = 0) -> dict:
        raw = self.read(off, 16)
        if raw[:4] != MAGIC:
            raise ValueError("not a LIBU archive at 0x%X: %r" % (off, raw[:4]))
        flags, count, reserved = struct.unpack_from("<3I", raw, 4)
        return {"off": off, "flags": flags, "count": count, "reserved": reserved}

    def entries(self, off: int = 0) -> list:
        head = self.header(off)
        count = head["count"]
        if count > 4_000_000:
            raise ValueError("implausible entry count %d at 0x%X" % (count, off))
        blob = self.read(off + 16, count * ENTRY_SIZE)
        out = []
        for i in range(count):
            ent = blob[i * ENTRY_SIZE:(i + 1) * ENTRY_SIZE]
            name = ent[:0x40].decode("utf-16le", "replace").split("\x00")[0]
            flags, size, rel_off, pad = struct.unpack_from("<4I", ent, 0x40)
            out.append({
                "name": name,
                "flags": flags,
                "size": size,
                "off": off + rel_off,
                "rel_off": rel_off,
                "pad": pad,
            })
        return out

    def member(self, ent: dict) -> bytes:
        return self.read(ent["off"], ent["size"])


def mgf_to_png(blob: bytes) -> bytes:
    """`MalieGF\\0` is the PNG signature slot of an otherwise normal PNG stream."""
    if blob[:8] == b"MalieGF\x00":
        return b"\x89PNG\r\n\x1a\n" + blob[8:]
    return blob
