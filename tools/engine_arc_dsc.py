#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""BGI / Ethornell `DSC FORMAT 1.00` script: decryption, Huffman, text.

Format (per Operation Bellflower's Ethornell write-ups, verified against the
217 scenario files of 080-Kira Kira):

    +0x00  char[16]  "DSC FORMAT 1.00\\0"
    +0x10  u32        hash            (seed for the byte decryptor below)
    +0x14  u32        decrypted_size  (uncompressed length)
    +0x18  8 bytes    unused
    +0x20  512 bytes  encrypted Huffman tree: byte i = depth of the leaf for
                      symbol i; depth 0 = symbol unused
    +0x220 ...        Huffman-coded payload, MSB-first

Byte decryptor (C uint32 wraparound is essential):

    edx = 20021 * lo16(hash)                       (mod 2^32)
    eax = 20021 * hi16(hash) + 346 * hash + hi16(edx)
    hash = (lo16(eax) << 16) + lo16(edx) + 1
    plain = (cipher - lo8(eax)) mod 256

Decompressed payload is `BurikoCompiledScriptVer1.00`, a 4-byte instruction
stream plus a NUL-separated cp932 string table.  Dialogue is:
`03 00 00 00 <u32 addr>` (push string) immediately followed by
`40 01` (opcode 140, show message); `addr` is relative to the end of the
header whose size is the u32 at +0x1c of the *decompressed* file.
"""
from __future__ import annotations

import struct

MAGIC = b"DSC FORMAT 1.00\x00"


class DscError(ValueError):
    pass


def _decrypt_tree(blob: bytes, hash_: int) -> list[int]:
    """512 decrypted depths; advances nothing (caller slices the payload)."""
    depths = []
    h = hash_
    for i in range(512):
        c = blob[0x20 + i]
        edx = (20021 * (h & 0xFFFF)) & 0xFFFFFFFF
        eax = (20021 * ((h >> 16) & 0xFFFF) + 346 * h + ((edx >> 16) & 0xFFFF)) & 0xFFFFFFFF
        h = (((eax & 0xFFFF) << 16) + (edx & 0xFFFF) + 1) & 0xFFFFFFFF
        depths.append((c - (eax & 0xFF)) & 0xFF)
    return depths


class _Node:
    __slots__ = ("value", "children")

    def __init__(self) -> None:
        self.value: int | None = None
        self.children: list[_Node] | None = None


def _build_tree(depths: list[int]) -> _Node:
    by_depth: dict[int, list[int]] = {}
    for sym, d in enumerate(depths):
        if d:
            by_depth.setdefault(d, []).append(sym)
    if not by_depth:
        raise DscError("empty Huffman tree (all depths 0)")
    max_depth = max(by_depth)

    def build(node: _Node, depth: int) -> None:
        if not by_depth[max_depth]:
            return
        node.children = [_Node(), _Node()]
        for child in node.children:
            nxt = by_depth.get(depth + 1)
            if nxt:
                child.value = nxt.pop(0)
            else:
                build(child, depth + 1)

    root = _Node()
    build(root, 0)
    return root


class _Bits:
    __slots__ = ("data", "pos", "buf", "n")

    def __init__(self, data: bytes) -> None:
        self.data = data
        self.pos = 0
        self.buf = 0
        self.n = 0

    def read(self, count: int) -> int:
        while self.n < count:
            if self.pos >= len(self.data):
                raise DscError("bitstream exhausted")
            self.buf = ((self.buf << 8) | self.data[self.pos]) & 0xFFFFFFFF
            self.pos += 1
            self.n += 8
        self.n -= count
        return (self.buf >> self.n) & ((1 << count) - 1)


def decompress(d: bytes) -> bytes:
    """Decrypt + Huffman-decompress one DSC file; raises DscError if bogus."""
    if len(d) < 0x220 or d[:16] != MAGIC:
        raise DscError(f"bad magic {d[:16]!r}")
    hash_, size = struct.unpack_from("<II", d, 0x10)
    if not (0 < size <= 1 << 26):
        raise DscError(f"implausible decrypted_size {size}")
    root = _build_tree(_decrypt_tree(d, hash_))
    bits = _Bits(d[0x220:])
    out = bytearray()
    while len(out) < size:
        node = root
        while node.children is not None:
            node = node.children[bits.read(1)]
        if node.value is None:
            raise DscError("walked into an empty leaf")
        if node.value >= 0x100:
            count = (node.value & 0xFF) + 2
            offset = bits.read(12) + 2
            if offset > len(out):
                raise DscError(f"back-reference {offset} beyond {len(out)} bytes")
            for _ in range(count):
                out.append(out[-offset])
        else:
            out.append(node.value)
    return bytes(out)


# ---------------------------------------------------------------------------
# BurikoCompiledScript instruction stream
# ---------------------------------------------------------------------------
SCRIPT_MAGIC = b"BurikoCompiledScriptVer1.00"


def script_strings(d: bytes) -> list[tuple[int, str]]:
    """(offset, text) for every NUL-separated string in a decompressed script."""
    out = []
    pos = 0
    for raw in d.split(b"\x00"):
        if len(raw) >= 2:
            try:
                s = raw.decode("cp932")
            except UnicodeDecodeError:
                s = raw.decode("cp932", "replace")
            out.append((pos, s))
        pos += len(raw) + 1
    return out


def header_size(d: bytes) -> int:
    """Byte offset where the instruction stream starts."""
    if d[:len(SCRIPT_MAGIC)] == SCRIPT_MAGIC:
        return struct.unpack_from("<I", d, 0x1C)[0]
    return 0x28


def messages(d: bytes) -> list[tuple[int, int]]:
    """(string_offset, addr) for every `push string` before a `show message`.

    Opcode 3 pushes the string at the following u32 address; opcode 0x140
    displays whatever is on top of the stack.  Keeping the pair means a line
    of dialogue is recoverable even when the same string is reused.
    """
    hs = header_size(d)
    n = len(d)
    out = []
    i = hs
    last_addr: int | None = None
    while i + 4 <= n:
        op = struct.unpack_from("<H", d, i)[0]
        if op == 3 and i + 8 <= n:
            last_addr = struct.unpack_from("<I", d, i + 4)[0]
            i += 8
            continue
        if op == 0x140:
            if last_addr is not None:
                out.append((hs + last_addr, last_addr))
            last_addr = None
            i += 4
            continue
        i += 4
    return out
