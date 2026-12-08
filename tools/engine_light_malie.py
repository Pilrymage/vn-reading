#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""light / Malie engine: EXEC script reader for `.lib`-era and `data.dat`-era games.

Format facts were reconstructed from the public Malie reverse-engineering work
(SExtractor `tools/Malie`, GARbro `ArcLIB`, and the Malie script notes in
`Akaruzi/dies_aitrans`), then verified locally against Dies irae 057 and
Ikabey 066 by checking that the parse of the segment chain ends exactly at EOF.

EXEC plain layout (after the zlib / exec-crypt layer is removed):

    seg0 ident table : u32 cnt + cnt * (String + VarType-chain + 4*u32) + u32 tail
    seg1 functions   : u32 cnt + cnt * (String + 3*u32)
    seg2 labels      : u32 cnt + cnt * (String + u32)
    seg3 string pool : u32 len + block  (NUL separated UTF-16LE strings)
    seg4 code        : u32 len + block
    seg5 message pool: u32 len + block
    seg6 message tab : u32 cnt + cnt * u32 (v0)  |  cnt * (u32 off, u32 len) (v1/v2)

String = u32 (len | 0x80000000) + UTF-16LE bytes including the trailing NUL.

Dies irae 057 keeps EXEC as a PE resource of type/name `EXEC`, zlib deflated
(`78 9c`), inside malie_chs.exe.  Ikabey 066 ships it already plaintext as
`data/system/exec.dat`.  Message tokens: `00 07` introduces voice/ruby/pause/
page controls; bare `00 01..00 06` are colour/style/face effects; `00 0A` is a
hard line break.
"""
from __future__ import annotations

import struct
import zlib

STRING_FLAG = 0x80000000

CTRL_LEAD = 0x0007
CTRL_VOICE = 0x0008
CTRL_RUBY = 0x0001
CTRL_PAUSE = 0x0004
CTRL_PAGE = 0x0006
CTRL_STREND = 0x0009
RUBY_SEP = 0x000A
NUL = 0x0000

EFX_COLOR = 0x0001
EFX_COLOREND = 0x0002
EFX_STYLE = 0x0003
EFX_STYLEEND = 0x0004
EFX_STAMP = 0x0006
HARD_BR = 0x000A

OPEN_BR = set("「『（【〔《〈｢〖〘“\"'")
CLOSE_BR = set("」』）】〕》〉｣〗〙”\"'")
SPACES = set(" \u3000\t\n\r")


class Reader:
    __slots__ = ("d", "off")

    def __init__(self, data, off=0):
        self.d = data
        self.off = off

    def u16(self):
        v = struct.unpack_from("<H", self.d, self.off)[0]
        self.off += 2
        return v

    def u32(self):
        v = struct.unpack_from("<I", self.d, self.off)[0]
        self.off += 4
        return v

    def string(self):
        blen = self.u32() & ~STRING_FLAG
        raw = self.d[self.off:self.off + blen]
        self.off += blen
        return raw

    def vartype(self):
        while True:
            tag = self.u32()
            if tag == 0:
                return
            self.u32()

    def block(self):
        blen = self.u32()
        b = self.d[self.off:self.off + blen]
        self.off += blen
        return b


class ExecImage:
    """Parse a Malie EXEC image; expose messages and the seg3 string pool."""

    def __init__(self, data: bytes):
        self._total = len(data)
        first4 = struct.unpack_from("<I", data, 0)[0] if len(data) >= 4 else 0
        self.version = 0
        if first4 > 5000 or first4 == 0:
            at2 = struct.unpack_from("<I", data, 2)[0] if len(data) >= 6 else 0
            if (at2 & STRING_FLAG) and (at2 & ~STRING_FLAG) < 10000:
                self.version = 1
        r = Reader(data)
        if self.version == 1:
            self._parse_v1(data, r)
        else:
            self._parse_v0(data, r)

    def _parse_v0(self, data, r):
        cnt = r.u32()
        for _ in range(cnt):
            r.string()
            r.vartype()
            for _ in range(4):
                r.u32()
        r.u32()  # ident tail
        fn = r.u32()
        for _ in range(fn):
            r.string()
            for _ in range(3):
                r.u32()
        ln = r.u32()
        for _ in range(ln):
            r.string()
            r.u32()
        self.seg3 = r.block()
        self.code = r.block()

        pivot = r.off
        val = struct.unpack_from("<I", data, pivot)[0]
        is_v2 = False
        if 0 < val < 200000:
            after = pivot + 4 + val * 8
            if after + 4 <= len(data):
                cand = struct.unpack_from("<I", data, after)[0]
                if after + 4 + cand == len(data):
                    is_v2 = True
        if is_v2:
            self.version = 2
            n = r.u32()
            self._pairs = [(r.u32(), r.u32()) for _ in range(n)]
            self.seg5 = r.block()
        else:
            self.seg5 = r.block()
            n = r.u32()
            self._offsets = list(struct.unpack_from("<%dI" % n, data, r.off))
            r.off += 4 * n
            self._pairs = None
        self._parsed_end = r.off

    def _parse_v1(self, data, r):
        r.u16()  # header (0)
        while r.off + 4 <= len(data):
            peek = struct.unpack_from("<I", data, r.off)[0]
            if not (peek & STRING_FLAG):
                break
            r.string()
            r.vartype()
            for _ in range(4):
                r.u32()
        r.u32()
        fn = r.u32()
        for _ in range(fn):
            r.string()
            for _ in range(3):
                r.u32()
        ln = r.u32()
        for _ in range(ln):
            r.string()
            r.u32()
        self.seg3 = r.block()
        self.code = r.block()
        n = r.u32()
        self._pairs = [(r.u32(), r.u32()) for _ in range(n)]
        self.seg5 = r.block()
        self._parsed_end = r.off

    # -- access -----------------------------------------------------------
    def ok(self) -> bool:
        return self._parsed_end == self._total

    def message_count(self) -> int:
        return len(self._pairs) if self._pairs is not None else len(self._offsets)

    def message_raw(self, i: int) -> bytes:
        if self._pairs is not None:
            off, ln = self._pairs[i]
            return self.seg5[off:off + ln]
        s = self._offsets[i]
        e = self._offsets[i + 1] if i + 1 < len(self._offsets) else len(self.seg5)
        return self.seg5[s:e]


def units(raw: bytes) -> list[int]:
    return [raw[k] | (raw[k + 1] << 8) for k in range(0, len(raw) - 1, 2)]


def parse_message(raw: bytes) -> list[tuple]:
    """Message bytes -> tokens: text / voice / ruby / pause / page / strend /
    raw07 / color / colorend / style / styleend / stamp / br / nul."""
    u = units(raw)
    n = len(u)
    toks: list[tuple] = []
    buf: list[int] = []
    j = 0

    def flush():
        if buf:
            toks.append(("text", "".join(chr(c) for c in buf)))
            buf.clear()

    while j < n:
        x = u[j]
        if x == CTRL_LEAD and j + 1 < n:
            sub = u[j + 1]
            if sub == CTRL_VOICE:
                flush()
                j += 2
                name = []
                while j < n and u[j] != NUL:
                    name.append(chr(u[j]))
                    j += 1
                j += 1
                toks.append(("voice", "".join(name)))
                continue
            if sub == CTRL_RUBY:
                flush()
                j += 2
                k, y = [], []
                while j < n and u[j] != RUBY_SEP:
                    k.append(chr(u[j]))
                    j += 1
                j += 1
                while j < n and u[j] != NUL:
                    y.append(chr(u[j]))
                    j += 1
                j += 1
                toks.append(("ruby", "".join(k), "".join(y)))
                continue
            if sub == CTRL_PAUSE:
                flush()
                toks.append(("pause",))
                j += 2
                continue
            if sub == CTRL_PAGE:
                flush()
                toks.append(("page",))
                j += 2
                continue
            if sub == CTRL_STREND:
                flush()
                toks.append(("strend",))
                j += 2
                continue
            flush()
            toks.append(("raw07", sub))
            j += 2
            continue
        if x == EFX_COLOR and j + 3 < n:
            flush()
            toks.append(("color", u[j + 1], u[j + 2], u[j + 3]))
            j += 4
            continue
        if x == EFX_COLOREND:
            flush()
            toks.append(("colorend",))
            j += 1
            continue
        if x == EFX_STYLE and j + 1 < n:
            flush()
            toks.append(("style", u[j + 1]))
            j += 2
            continue
        if x == EFX_STYLEEND:
            flush()
            toks.append(("styleend",))
            j += 1
            continue
        if x == EFX_STAMP and j + 1 < n:
            flush()
            toks.append(("stamp", u[j + 1]))
            j += 2
            continue
        if x == HARD_BR:
            flush()
            toks.append(("br",))
            j += 1
            continue
        if x == NUL:
            flush()
            toks.append(("nul",))
            j += 1
            continue
        if x < 0x20:
            flush()
            toks.append(("raw07", -x))
            j += 1
            continue
        buf.append(x)
        j += 1
    flush()
    return toks


def message_text(toks: list[tuple]) -> tuple[str, str]:
    """-> (voice_prefix, readable text). Control tokens are dropped, ruby keeps
    its kanji, hard breaks and inner page breaks become newlines."""
    voice = ""
    parts: list[str] = []
    for t in toks:
        k = t[0]
        if k == "voice" and not voice:
            voice = t[1]
        elif k == "text":
            parts.append(t[1])
        elif k == "ruby":
            parts.append(t[1])
        elif k in ("br", "page"):
            parts.append("\n")
    return voice, "".join(parts)


def split_seg3(seg3: bytes) -> list[str]:
    out: list[str] = []
    cur = bytearray()
    i = 0
    n = len(seg3)
    while i + 1 < n:
        cp = seg3[i] | (seg3[i + 1] << 8)
        if cp == 0:
            out.append(cur.decode("utf-16le", "ignore"))
            cur.clear()
        else:
            cur.append(seg3[i])
            cur.append(seg3[i + 1])
        i += 2
    return out


# ---------------------------------------------------------------------------
#  container layers
# ---------------------------------------------------------------------------
def _rva_to_off(secs, rva: int) -> int:
    for vrva, vsize, rawptr, rawsize in secs:
        if vrva <= rva < vrva + max(vsize, rawsize):
            return rawptr + (rva - vrva)
    raise ValueError("RVA 0x%X not in any section" % rva)


def _res_entries(data, base, off):
    """Yield (name_or_id, is_dir, offset) for one resource directory."""
    n_named = struct.unpack_from("<H", data, off + 12)[0]
    n_id = struct.unpack_from("<H", data, off + 14)[0]
    for i in range(n_named + n_id):
        e = off + 16 + i * 8
        name, target = struct.unpack_from("<II", data, e)
        if name & 0x80000000:
            so = base + (name & 0x7FFFFFFF)
            ln = struct.unpack_from("<H", data, so)[0]
            nm = data[so + 2:so + 2 + ln * 2].decode("utf-16le", "replace")
        else:
            nm = name
        yield nm, bool(target & 0x80000000), base + (target & 0x7FFFFFFF)


def pe_resource(data: bytes, type_name: str, res_name: str) -> bytes | None:
    """Return raw bytes of the PE resource <type_name>/<res_name>/<lang>."""
    if data[:2] != b"MZ":
        return None
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    if data[pe:pe + 4] != b"PE\x00\x00":
        return None
    coff = pe + 4
    nsec = struct.unpack_from("<H", data, coff + 2)[0]
    optsz = struct.unpack_from("<H", data, coff + 16)[0]
    opt = coff + 20
    if struct.unpack_from("<H", data, opt)[0] != 0x10B:
        return None
    res_rva, _res_size = struct.unpack_from("<II", data, opt + 96 + 16)
    secs = []
    secoff = opt + optsz
    for i in range(nsec):
        b = secoff + i * 40
        vsize, vrva = struct.unpack_from("<II", data, b + 8)[0], struct.unpack_from("<I", data, b + 12)[0]
        rawsize, rawptr = struct.unpack_from("<II", data, b + 16)
        secs.append((vrva, vsize, rawptr, rawsize))
    base = _rva_to_off(secs, res_rva)
    for nm, is_dir, off in _res_entries(data, base, base):
        if not is_dir or nm != type_name:
            continue
        for nm2, is_dir2, off2 in _res_entries(data, base, off):
            if not is_dir2 or nm2 != res_name:
                continue
            for _nm3, is_dir3, off3 in _res_entries(data, base, off2):
                if is_dir3:
                    continue
                rva, size = struct.unpack_from("<II", data, off3)
                fo = _rva_to_off(secs, rva)
                return data[fo:fo + size]
    return None


def load_exec(path: str) -> tuple[bytes, str]:
    """Read EXEC from a malie.exe-like PE or from a plain exec.dat file.
    Returns (plain exec bytes, layer description)."""
    with open(path, "rb") as f:
        raw = f.read()
    layer = "plain"
    if raw[:2] == b"MZ":
        res = pe_resource(raw, "EXEC", "EXEC")
        if res is None:
            raise ValueError("no EXEC resource in %s" % path)
        raw = res
        layer = "pe-resource"
    if raw[:2] == b"\x78\x9c":
        raw = zlib.decompress(raw)
        layer += "+zlib"
    return raw, layer
