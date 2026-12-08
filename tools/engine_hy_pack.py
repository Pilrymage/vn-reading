#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""HyPack ``.pak`` reader + Cocotte/Mariel decompressors (Kogado "Hypatia" engine).

Header (16 bytes) --- confirmed against GARbro ``ArcFormats/Hypatia/ArcKogado.cs``
and verified byte-exactly on ``093-Symphonic Rain``:

    +0x00  char[6]  "HyPack"
    +0x06  u16      version: 0x100 -> 32B entries, 0x200 -> 40B, 0x300/0x301 -> 48B
    +0x08  u32      index_offset_rel        (index at 0x10 + this, 16B aligned)
    +0x0C  i32      entry_count

Entry (48 bytes, version 0x300+):

    +0x00  char[0x15] name (cp932, NUL padded)   <- this is the "variable field"
    +0x15  char[3]    ext  (cp932, NUL padded)
    +0x18  u32        offset   (relative to data base 0x10)
    +0x1C  u32        unpacked_size
    +0x20  u32        packed_size
    +0x24  u8         compression: 0 store / 1 Mariel / 2 Cocotte / 3 XOR 0xff
    +0x25  u8         has_checksum
    +0x26  u16        crc16
    +0x28  i64        filetime (ticks)

Tail: 2 bytes CRC16 of the whole archive.
Data blocks are 0x10-aligned, hence "holes" between entries.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

RANGECODER_BLOCKSIZE = 0x2000

# ---------------------------------------------------------------- QS model ---
# 257 symbols, sum == 4096 (1 << 12).
_INITFREQ = (
    [1400, 640, 320, 240, 160, 120, 80, 64]
    + [48, 40, 32, 24, 20, 20, 20, 20]
    + [16, 16, 16, 16, 12, 12, 12, 12]
    + [12, 12, 8, 8, 8, 8, 8, 8]
    + [6] * 8 + [6] * 8
    + [5] * 8 + [5] * 8
    + [4] * 32
    + [3] * 32
    + [3] * 6 + [2] * 2
    + [2] * 120
    + [2]
)
assert len(_INITFREQ) == 257 and sum(_INITFREQ) == 4096, (len(_INITFREQ), sum(_INITFREQ))


class QSModel:
    """Quasistatic probability model (Michael Schindler), decode side only."""

    TBLSHIFT = 7

    def __init__(self, n=257, lg_totf=12, rescale=2000, init=_INITFREQ):
        self.n = n
        self.targetrescale = rescale
        self.searchshift = max(0, lg_totf - self.TBLSHIFT)
        self.cf = [0] * (n + 1)
        self.newf = [0] * (n + 1)
        self.cf[n] = 1 << lg_totf
        self.cf[0] = 0
        self.search = [0] * ((1 << self.TBLSHIFT) + 1)
        self.search[1 << self.TBLSHIFT] = n - 1
        self.reset(init)

    def reset(self, init):
        self.rescale = (self.n >> 4) | 2
        self.nextleft = 0
        n = self.n
        if init is None:
            initval = self.cf[n] // n
            end = self.cf[n] % n
            for i in range(end):
                self.newf[i] = initval + 1
            for i in range(end, n):
                self.newf[i] = initval
        else:
            for i in range(n):
                self.newf[i] = init[i]
        self._dorescale()

    def _dorescale(self):
        if self.nextleft:
            self.incr += 1
            self.left = self.nextleft
            self.nextleft = 0
            return
        if self.rescale < self.targetrescale:
            self.rescale <<= 1
            if self.rescale > self.targetrescale:
                self.rescale = self.targetrescale
        n = self.n
        cf = missing = self.cf[n]
        cf_arr, newf = self.cf, self.newf
        for i in range(n - 1, 0, -1):
            tmp = newf[i]
            cf -= tmp
            cf_arr[i] = cf
            tmp = (tmp >> 1) | 1
            missing -= tmp
            newf[i] = tmp
        if cf != newf[0]:
            raise ValueError("QSModel.dorescale out of sync")
        newf[0] = (newf[0] >> 1) | 1
        missing -= newf[0]
        self.incr = missing // self.rescale
        self.nextleft = missing % self.rescale
        self.left = self.rescale - self.nextleft

        search = self.search
        shift = self.searchshift
        i = n
        while i != 0:
            end = (cf_arr[i] - 1) >> shift
            i -= 1
            start = cf_arr[i] >> shift
            while start <= end:
                search[start] = i
                start += 1

    def get_freq(self, sym):
        lt = self.cf[sym]
        return self.cf[sym + 1] - lt, lt

    def get_sym(self, lt_f):
        tmp = lt_f >> self.searchshift
        lo = self.search[tmp]
        hi = self.search[tmp + 1] + 1
        cf = self.cf
        while lo + 1 < hi:
            mid = (lo + hi) >> 1
            if lt_f < cf[mid]:
                hi = mid
            else:
                lo = mid
        return lo

    def update(self, sym):
        if self.left <= 0:
            self._dorescale()
        self.left -= 1
        self.newf[sym] += self.incr


class RangeDecoder:
    """CRangeCoder from KogadoCocotte.cs (decode only), 32-bit wraparound."""

    CODE_BITS = 32
    SHIFT_BITS = CODE_BITS - 9          # 23
    EXTRA_BITS = (CODE_BITS - 2) % 8 + 1  # 7
    TOP = 1 << (CODE_BITS - 1)
    BOTTOM = TOP >> 8

    def __init__(self):
        self.qsm = QSModel()

    def reset(self):
        self.qsm = QSModel()

    def decode(self, src: bytes, dest_size: int) -> bytes:
        self.low = self.range = self.help = 0
        self.buffer = 0
        self.src = src
        self.si = 0
        self.send = len(src)
        out = bytearray()
        if not self._start():
            return b""
        qsm = self.qsm
        while self.si < self.send:
            ltfreq = self._decode_culshift(12)
            ch = qsm.get_sym(ltfreq)
            if ch == 256:
                break
            if len(out) >= dest_size:
                return b""
            out.append(ch)
            syfreq, ltfreq = qsm.get_freq(ch)
            self._update(syfreq, ltfreq, 1 << 12)
            qsm.update(ch)
        syfreq, ltfreq = qsm.get_freq(256)
        self._update(syfreq, ltfreq, 1 << 12)
        self._normalize()
        return bytes(out)

    # -- internals --
    def _getbyte(self):
        if self.si >= self.send:
            return -1
        b = self.src[self.si]
        self.si += 1
        return b

    def _start(self):
        if self._getbyte() < 0:
            return False
        b = self._getbyte()
        if b < 0:
            return False
        self.buffer = b
        self.low = b >> (8 - self.EXTRA_BITS)
        self.range = 1 << self.EXTRA_BITS
        return True

    def _normalize(self):
        while self.range <= self.BOTTOM:
            low = ((self.low << 8) | ((self.buffer << self.EXTRA_BITS) & 0xFF)) & 0xFFFFFFFF
            b = self._getbyte()
            if b < 0:
                self.low = low
                return False
            self.buffer = b
            self.low = (low | (b >> (8 - self.EXTRA_BITS))) & 0xFFFFFFFF
            self.range = (self.range << 8) & 0xFFFFFFFF
        return True

    def _decode_culshift(self, shift):
        self._normalize()
        self.help = self.range >> shift
        tmp = self.low // self.help
        if tmp >> shift:
            return (1 << shift) - 1
        return tmp

    def _update(self, sy_f, lt_f, tot_f):
        tmp = (self.help * lt_f) & 0xFFFFFFFF
        self.low = (self.low - tmp) & 0xFFFFFFFF
        if lt_f + sy_f < tot_f:
            self.range = (self.help * sy_f) & 0xFFFFFFFF
        else:
            self.range = (self.range - tmp) & 0xFFFFFFFF


# -------------------------------------------------------------------- MTF ----
class MTF:
    def __init__(self):
        self.table = list(range(256))

    def decode(self, src: bytes) -> bytes:
        table = self.table
        out = bytearray(len(src))
        for i, n in enumerate(src):
            c = table[n]
            if n:
                del table[n]
                table.insert(0, c)
            out[i] = c
        return bytes(out)


# -------------------------------------------------------------------- BWT ----
def bwt_decode(src: bytes, size: int) -> bytes:
    """Inverse BWT as in BWTEncode.Decode (``size`` = full block incl. 2B top)."""
    top = src[0] | (src[1] << 8)
    size -= 2
    body = src[2:2 + size]
    count = [0] * 257
    for b in body:
        count[b] += 1
    for i in range(1, 257):
        count[i] += count[i - 1]
    order = [0] * size
    for i in range(size - 1, -1, -1):
        b = body[i]
        count[b] -= 1
        order[count[b]] = i
    out = bytearray(size)
    ptr = order[top]
    for i in range(size):
        out[i] = body[ptr]
        ptr = order[ptr]
    return bytes(out)


# ----------------------------------------------------------------- Cocotte ---
def cocotte_decode(data: bytes) -> bytes:
    """Kogado Cocotte: u16 src_size + u16 dest_size per block, BWT+MTF+range coder."""
    out = bytearray()
    rd = RangeDecoder()
    mtf = MTF()
    pos = 0
    n = len(data)
    while pos < n:
        if pos + 4 >= n:
            raise ValueError("cocotte: truncated block header at %#x" % pos)
        src_size, dest_size = struct.unpack_from("<HH", data, pos)
        comp_size = src_size - 4
        decomp_size = dest_size + 2
        if pos + src_size > n:
            raise ValueError("cocotte: block overruns at %#x" % pos)
        if src_size <= 4 or dest_size == 0:
            raise ValueError("cocotte: bad sizes at %#x" % pos)
        if comp_size == decomp_size:
            buf = data[pos + 4:pos + 4 + comp_size]
            rd.reset()
        else:
            raw = data[pos + 4:pos + 4 + comp_size]
            buf = rd.decode(raw, decomp_size)
            if len(buf) != decomp_size:
                raise ValueError("cocotte: range-decoded %d != %d @%#x"
                                 % (len(buf), decomp_size, pos))
        buf = mtf.decode(buf)
        out += bwt_decode(buf, decomp_size)
        pos += src_size
    return bytes(out)


# ------------------------------------------------------------------ Mariel ---
def mariel_unpack(data: bytes, dest_size: int) -> bytes:
    """LZSS variant (MarielEncoder.Unpack), used by compression type 1."""
    out = bytearray()
    pos = 0
    bits = 0
    n = len(data)
    while dest_size > 0:
        carry = bool(bits & 0x80000000)
        bits = (bits << 1) & 0xFFFFFFFF
        if bits == 0:
            if pos + 4 > n:
                break
            bits = struct.unpack_from("<I", data, pos)[0]
            pos += 4
            carry = bool(bits & 0x80000000)
            bits = ((bits << 1) | 1) & 0xFFFFFFFF
        if pos >= n:
            break
        b = data[pos]
        pos += 1
        if not carry:
            out.append(b)
            dest_size -= 1
            continue
        offset = (b & 0x0F) + 1
        count = ((b >> 4) & 0x0F) + 1
        if count == 0x0F:
            if pos >= n:
                break
            count = data[pos]
            pos += 1
        if offset >= 0x0B:
            offset -= 0x0B
            offset <<= 8
            if pos >= n:
                break
            offset |= data[pos]
            pos += 1
        count = min(count, dest_size)
        src = len(out) - offset
        if src < 0 or src >= len(out):
            break
        for _ in range(count):
            out.append(out[src])
            src += 1
        dest_size -= count
    return bytes(out)


# --------------------------------------------------------------- container ---
@dataclass
class HyEntry:
    name: str
    offset: int
    unpacked: int
    size: int
    comp: int
    crc: int
    filetime: int


class HyPack:
    def __init__(self, path):
        self.path = Path(path)
        self.data = self.path.read_bytes()
        d = self.data
        if d[:6] != b"HyPack":
            raise ValueError("%s: not a HyPack archive" % self.path)
        self.version = struct.unpack_from("<H", d, 6)[0]
        self.index_off = 0x10 + struct.unpack_from("<I", d, 8)[0]
        self.count = struct.unpack_from("<i", d, 12)[0]
        self.entry_size = {0x100: 32, 0x200: 40}.get(self.version, 48)
        self.entries = self._parse_index()

    def _parse_index(self):
        d = self.data
        es = self.entry_size
        base = self.index_off
        out = []
        for i in range(self.count):
            b = d[base + i * es: base + (i + 1) * es]
            if len(b) < es:
                raise ValueError("index truncated at entry %d" % i)
            name = b[0:0x15].split(b"\0")[0].decode("cp932", "replace")
            ext = b[0x15:0x18].split(b"\0")[0].decode("cp932", "replace")
            if not name:
                name = "%05d" % i
            if ext:
                name += "." + ext
            if self.version >= 0x200:
                off, unpacked, size = struct.unpack_from("<III", b, 0x18)
                comp = b[0x24]
            else:
                off = struct.unpack_from("<I", b, 0x18)[0]
                size = struct.unpack_from("<I", b, 0x1C)[0]
                unpacked, comp = size, 0
            crc = struct.unpack_from("<H", b, 0x26)[0] if es >= 48 else 0
            ft = struct.unpack_from("<q", b, 0x28)[0] if es >= 48 else 0
            out.append(HyEntry(name, 0x10 + off, unpacked, size, comp, crc, ft))
        return out

    def read(self, name_or_entry) -> bytes:
        e = name_or_entry
        if isinstance(e, str):
            e = next(x for x in self.entries if x.name == name_or_entry)
        raw = self.data[e.offset:e.offset + e.size]
        if e.comp == 0:
            return raw
        if e.comp == 1:
            return mariel_unpack(raw, e.unpacked)
        if e.comp == 2:
            return cocotte_decode(raw)
        if e.comp == 3:
            return bytes(b ^ 0xFF for b in raw)
        raise ValueError("unknown compression %d for %s" % (e.comp, e.name))

    def names(self):
        return [e.name for e in self.entries]


if __name__ == "__main__":
    import sys
    p = HyPack(sys.argv[1])
    print("%s: ver=%#x entries=%d index=%#x" % (p.path.name, p.version, p.count, p.index_off))
    for e in p.entries:
        print("  %-28s off=%#010x packed=%-7d unpacked=%-7d comp=%d" %
              (e.name, e.offset, e.size, e.unpacked, e.comp))
