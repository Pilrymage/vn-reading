#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Minimal PSB (M2 "Emote") reader, ported from the `emote-psb 0.8.0` crate.

The crate lives at
  %USERPROFILE%\\.cargo\\registry\\src\\index.crates.io-*\\emote-psb-0.8.0\\
and is what `xp3-brute` itself links against, so this is the authoritative
layout rather than a guess (src/psb/read.rs, src/value/util.rs, src/value/mod.rs,
src/psb/btree/mod.rs).

Header (44 bytes for version 3):

    u32 signature 'PSB\0' | u16 version | u16 encrypted | u32 header_length
    u32 name_offset | u32 string_offset | u32 string_data_start
    u32 resource_offset | u32 resource_lengths | u32 resource_data_start
    u32 entrypoint | u32 checksum (version > 2)

Type tags: 0x01 null, 0x02 false, 0x03 true, 0x04+N signed int (N bytes),
0x0D+N uint array, 0x15+N string table index (N bytes), 0x19+N resource index,
0x1D float0, 0x1E f32, 0x1F f64, 0x20 list, 0x21 object, 0x22+N extra resource.

Container layout: a uint array of offsets (and, for objects, a uint array of
name indices) followed by the payload; every child offset is relative to the
payload start.
"""
from __future__ import annotations

import struct

SIG = b"PSB\x00"

T_NULL = 0x01
T_FALSE = 0x02
T_TRUE = 0x03
T_INT = 0x04  # + N bytes
T_UARR = 0x0C  # + N (1..8)
T_STR = 0x14  # + N (1..4)
T_RES = 0x18  # + N (1..4)
T_FLOAT0 = 0x1D
T_FLOAT = 0x1E
T_DOUBLE = 0x1F
T_LIST = 0x20
T_OBJECT = 0x21
T_EXTRA = 0x21  # + N (1..4)


class PsbError(Exception):
    pass


class Psb:
    def __init__(self, data: bytes):
        self.d = data
        if data[:4] != SIG:
            raise PsbError("bad signature")
        self.version, self.encrypted = struct.unpack_from("<HH", data, 4)
        if self.encrypted:
            raise PsbError("encrypted PSB (engine-level), not supported")
        (
            self.header_length,
            self.name_offset,
            self.string_offset,
            self.string_data_start,
            self.resource_offset,
            self.resource_lengths,
            self.resource_data_start,
            self.entrypoint,
        ) = struct.unpack_from("<8I", data, 8)
        self.checksum = struct.unpack_from("<I", data, 40)[0] if self.version > 2 else None
        self.names = self._read_names(self.name_offset)
        self.strings = self._read_strings()
        self.lenient = False
        self.nodes = 0
        self.budget = 0

    # ---- primitives -------------------------------------------------------
    def _u8(self, p: int) -> tuple[int, int]:
        return self.d[p], p + 1

    def _partial_uint(self, p: int, n: int) -> tuple[int, int]:
        if n == 0:
            return 0, p
        return int.from_bytes(self.d[p : p + n], "little"), p + n

    def _partial_int(self, p: int, n: int) -> tuple[int, int]:
        if n == 0:
            return 0, p
        v = int.from_bytes(self.d[p : p + n], "little", signed=False)
        if self.d[p + n - 1] > 0x7F:
            v |= -1 << (8 * n)
        return v, p + n

    def _uint_array(self, p: int) -> tuple[list[int], int]:
        tag, p = self._u8(p)
        len_n = tag - T_UARR
        if not 1 <= len_n <= 8:
            raise PsbError(f"uint array tag 0x{tag:02x} at {p-1}")
        ln, p = self._partial_uint(p, len_n)
        item_n, p = self._u8(p)
        item_n -= T_UARR
        out = []
        for _ in range(ln):
            v, p = self._partial_uint(p, item_n)
            out.append(v)
        return out, p

    # ---- tables -----------------------------------------------------------
    def _read_names(self, off: int) -> list[str]:
        p = off
        offsets, p = self._uint_array(p)
        tree, p = self._uint_array(p)
        indexes, p = self._uint_array(p)
        out: list[str] = []
        for index in indexes:
            ident = tree[index]
            name: list[int] = []
            while ident != 0:
                nxt = tree[ident]
                decoded = ident - offsets[nxt]
                ident = nxt
                name.append(decoded & 0xFF)
            name.reverse()
            out.append(bytes(name).decode("utf-8", "replace"))
        return out

    def _read_strings(self) -> list[str]:
        p = self.string_offset
        offsets, p = self._uint_array(p)
        base = self.string_data_start
        out: list[str] = []
        for o in offsets:
            s = base + o
            e = self.d.index(b"\x00", s)
            out.append(self.d[s:e].decode("utf-8", "replace"))
        return out

    # ---- values -----------------------------------------------------------
    def parse(self, p: int, depth: int = 0) -> tuple[object, int]:
        self.nodes += 1
        if self.budget and self.nodes > self.budget:
            raise PsbError("node budget exhausted")
        if depth > 200:
            raise PsbError("nesting too deep")
        tag, p = self._u8(p)
        if tag == T_NULL:
            return None, p
        if tag == T_FALSE:
            return False, p
        if tag == T_TRUE:
            return True, p
        if T_INT <= tag <= T_INT + 8:
            return self._partial_int(p, tag - T_INT)
        if T_UARR + 1 <= tag <= T_UARR + 8:
            p0 = p - 1
            arr, _ = self._uint_array(p0)
            # recompute end
            q = p0
            _, q = self._u8(q)
            ln, q = self._partial_uint(q, tag - T_UARR)
            item_n, q = self._u8(q)
            q += ln * (item_n - T_UARR)
            return arr, q
        if T_STR + 1 <= tag <= T_STR + 4:
            idx, p = self._partial_uint(p, tag - T_STR)
            if idx >= len(self.strings):
                raise PsbError(f"string index {idx} out of range")
            return self.strings[idx], p
        if T_RES + 1 <= tag <= T_RES + 4:
            idx, p = self._partial_uint(p, tag - T_RES)
            return ("<resource>", idx), p
        if tag == T_FLOAT0:
            return 0.0, p
        if tag == T_FLOAT:
            return struct.unpack_from("<f", self.d, p)[0], p + 4
        if tag == T_DOUBLE:
            return struct.unpack_from("<d", self.d, p)[0], p + 8
        if tag == T_LIST:
            offsets, p = self._uint_array(p)
            data_start = p
            items = []
            for o in offsets:
                try:
                    v, _ = self.parse(data_start + o, depth + 1)
                except Exception:
                    if not self.lenient:
                        raise
                    v = ("<bad>", data_start + o)
                items.append(v)
            return items, data_start
        if tag == T_OBJECT:
            name_ids, p = self._uint_array(p)
            offsets, p = self._uint_array(p)
            data_start = p
            obj: dict[str, object] = {}
            for nid, o in zip(name_ids, offsets):
                key = self.names[nid] if nid < len(self.names) else f"#{nid}"
                try:
                    v, _ = self.parse(data_start + o, depth + 1)
                except Exception:
                    if not self.lenient:
                        raise
                    v = ("<bad>", data_start + o)
                obj[key] = v
            return obj, data_start
        if T_EXTRA + 1 <= tag <= T_EXTRA + 4:
            idx, p = self._partial_uint(p, tag - T_EXTRA)
            return ("<extra>", idx), p
        raise PsbError(f"unknown tag 0x{tag:02x} at {p-1}")

    def root(self):
        return self.parse(self.entrypoint)[0]
