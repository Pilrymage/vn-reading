#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""RealLive `Seen.txt` reader (Key: Kanon SE / Little Busters / One).

Two layers, both reverse-engineered from public implementations rather than
guessed here:

1. Container — the file opens with up to 10000 `(i32 offset, i32 length)` pairs;
   a zero offset means "no such scene". This is what rlvm's `Archive::ReadTOC`
   does (`libreallive/archive.cc`).
2. Bytecode — each scene starts with a header where `+0x08` is the line-number
   table offset and `+0x20` is the code offset, then a byte stream of
   quoted/unquoted Shift-JIS strings interleaved with control opcodes. This is a
   port of VNTextPatch's `RealLiveDisassembler`.

Scenes may be stored raw (`CompressionType=0`, what Little Busters EX ships) or
NLS-compressed; `decompress` is rlvm's `compression::Decompress` including its
256-byte XOR mask, so both cases are covered.
"""
from __future__ import annotations

import struct
from pathlib import Path

XOR_MASK = bytes([
    0x8b, 0xe5, 0x5d, 0xc3, 0xa1, 0xe0, 0x30, 0x44, 0x00, 0x85, 0xc0, 0x74,
    0x09, 0x5f, 0x5e, 0x33, 0xc0, 0x5b, 0x8b, 0xe5, 0x5d, 0xc3, 0x8b, 0x45,
    0x0c, 0x85, 0xc0, 0x75, 0x14, 0x8b, 0x55, 0xec, 0x83, 0xc2, 0x20, 0x52,
    0x6a, 0x00, 0xe8, 0xf5, 0x28, 0x01, 0x00, 0x83, 0xc4, 0x08, 0x89, 0x45,
    0x0c, 0x8b, 0x45, 0xe4, 0x6a, 0x00, 0x6a, 0x00, 0x50, 0x53, 0xff, 0x15,
    0x34, 0xb1, 0x43, 0x00, 0x8b, 0x45, 0x10, 0x85, 0xc0, 0x74, 0x05, 0x8b,
    0x4d, 0xec, 0x89, 0x08, 0x8a, 0x45, 0xf0, 0x84, 0xc0, 0x75, 0x78, 0xa1,
    0xe0, 0x30, 0x44, 0x00, 0x8b, 0x7d, 0xe8, 0x8b, 0x75, 0x0c, 0x85, 0xc0,
    0x75, 0x44, 0x8b, 0x1d, 0xd0, 0xb0, 0x43, 0x00, 0x85, 0xff, 0x76, 0x37,
    0x81, 0xff, 0x00, 0x00, 0x04, 0x00, 0x6a, 0x00, 0x76, 0x43, 0x8b, 0x45,
    0xf8, 0x8d, 0x55, 0xfc, 0x52, 0x68, 0x00, 0x00, 0x04, 0x00, 0x56, 0x50,
    0xff, 0x15, 0x2c, 0xb1, 0x43, 0x00, 0x6a, 0x05, 0xff, 0xd3, 0xa1, 0xe0,
    0x30, 0x44, 0x00, 0x81, 0xef, 0x00, 0x00, 0x04, 0x00, 0x81, 0xc6, 0x00,
    0x00, 0x04, 0x00, 0x85, 0xc0, 0x74, 0xc5, 0x8b, 0x5d, 0xf8, 0x53, 0xe8,
    0xf4, 0xfb, 0xff, 0xff, 0x8b, 0x45, 0x0c, 0x83, 0xc4, 0x04, 0x5f, 0x5e,
    0x5b, 0x8b, 0xe5, 0x5d, 0xc3, 0x8b, 0x55, 0xf8, 0x8d, 0x4d, 0xfc, 0x51,
    0x57, 0x56, 0x52, 0xff, 0x15, 0x2c, 0xb1, 0x43, 0x00, 0xeb, 0xd8, 0x8b,
    0x45, 0xe8, 0x83, 0xc0, 0x20, 0x50, 0x6a, 0x00, 0xe8, 0x47, 0x28, 0x01,
    0x00, 0x8b, 0x7d, 0xe8, 0x89, 0x45, 0xf4, 0x8b, 0xf0, 0xa1, 0xe0, 0x30,
    0x44, 0x00, 0x83, 0xc4, 0x08, 0x85, 0xc0, 0x75, 0x56, 0x8b, 0x1d, 0xd0,
    0xb0, 0x43, 0x00, 0x85, 0xff, 0x76, 0x49, 0x81, 0xff, 0x00, 0x00, 0x04,
    0x00, 0x6a, 0x00, 0x76,
])

# Second-level XOR tables rlvm carries for individual KEY titles, keyed by the
# registry name. Little Busters EX is the only one of our five that needs it.
SECOND_XOR = {
    "LBEX": [((0xa8, 0x28, 0xfd, 0x71, 0xb4, 0x23, 0x64, 0x15, 0x96, 0x48, 0x8a, 0x43,
              0x62, 0x0e, 0xad, 0xf0), 256, 128),
             ((0xde, 0xd9, 0x4a, 0x18, 0xaf, 0x23, 0x1d, 0x9a, 0xac, 0x23, 0x25, 0x48,
               0xd8, 0xd4, 0x8f, 0xa7), 384, 128),
             ((0xde, 0xf1, 0xb7, 0x69, 0x1b, 0x00, 0x79, 0x8f, 0x3a, 0x6b, 0xaf, 0x0b,
               0xba, 0xda, 0x22, 0x57), 512, 16),
             ((0x76, 0xf1, 0xb7, 0x69, 0x1b, 0x00, 0x79, 0x8f, 0x3a, 0x6b, 0xaf, 0x0b,
               0xba, 0xda, 0x22, 0x57), 528, 113)],
}

MESSAGE_MODULE = 0x03
MESSAGE_FUNCTION = 0x0070
SELECT_MODULE = 0x02
SCENE_END = bytes([0x82, 0x72, 0x82, 0x85, 0x82, 0x85, 0x82, 0x8E, 0x82, 0x64,
                   0x82, 0x8E, 0x82, 0x84]) + b"\xff" * 32
SPECIAL = set(b"\x00\n!@,?#$\\a(){}[]")


class Cur:
    """Cursor over one scenario block."""

    def __init__(self, buf: bytes) -> None:
        self.b = buf
        self.p = 0

    def eof(self) -> bool:
        return self.p >= len(self.b)

    def peek(self) -> int:
        return self.b[self.p] if self.p < len(self.b) else 0

    def u8(self) -> int:
        if self.p >= len(self.b):
            raise EOFError
        v = self.b[self.p]
        self.p += 1
        return v

    def u16(self) -> int:
        if self.p + 2 > len(self.b):
            raise EOFError
        v = struct.unpack_from("<H", self.b, self.p)[0]
        self.p += 2
        return v

    def i32(self) -> int:
        if self.p + 4 > len(self.b):
            raise EOFError
        v = struct.unpack_from("<i", self.b, self.p)[0]
        self.p += 4
        return v


def decompress(src: bytes, dst_len: int) -> bytes:
    """rlvm compression::Decompress — NLS with the fixed 256-byte XOR mask."""
    dst = bytearray()
    pos, mask, bit = 8, 8, 1
    if pos >= len(src):
        return b""
    flag = src[pos] ^ XOR_MASK[mask]
    pos += 1
    mask = (mask + 1) & 0xFF
    while pos < len(src) and len(dst) < dst_len:
        if bit == 256:
            bit = 1
            flag = src[pos] ^ XOR_MASK[mask]
            pos += 1
            mask = (mask + 1) & 0xFF
        if flag & bit:
            dst.append(src[pos] ^ XOR_MASK[mask])
            pos += 1
            mask = (mask + 1) & 0xFF
        else:
            lo = src[pos] ^ XOR_MASK[mask]
            pos += 1
            mask = (mask + 1) & 0xFF
            hi = src[pos] ^ XOR_MASK[mask]
            pos += 1
            mask = (mask + 1) & 0xFF
            count = lo | (hi << 8)
            back = (count >> 4)
            run = (count & 0x0F) + 2
            rep = len(dst) - back
            if rep < 0:
                break
            for i in range(run):
                dst.append(dst[rep + i])
        bit <<= 1
    return bytes(dst)


def _scenario_body(block: bytes) -> tuple[bytes, int] | None:
    """Return `(bytecode, code_start)` for one TOC entry.

    The real header, from rlvm's `Header`/`Script` (`scenario.cc`):

        +0x08  i32   kidoku (read-flag) table offset
        +0x0c  i32   kidoku table length
        +0x20  i32   offset of the payload *inside this block*
        +0x24  i32   length after unpacking
        +0x28  i32   length as stored

    `src_off + src_len == len(block)` is the arithmetic that proves the reading
    (Little Busters EX: 1558 + 15198 = 16756). When the two lengths are equal the
    payload is stored as-is (`CompressionType=0`); otherwise it is NLS-packed.
    """
    if len(block) < 0x2C:
        return None
    src_off = struct.unpack_from("<i", block, 0x20)[0]
    dlen = struct.unpack_from("<i", block, 0x24)[0]
    src_len = struct.unpack_from("<i", block, 0x28)[0]
    if not (0 <= src_off and 0 < src_len and src_off + src_len <= len(block)):
        return None
    if not (0 < dlen <= 1 << 26):
        return None
    src = block[src_off:src_off + src_len]
    if src_len == dlen:
        return src, 0
    out = decompress(src, dlen)
    if len(out) < 32:
        return None
    return out, 0


class ScenarioParser:
    """Port of VNTextPatch RealLiveDisassembler, extended to keep text.

    `body` is the bytecode *after* unpacking, so disassembly starts at 0. The
    `+0x08`/`+0x20` offsets in VNTextPatch belong to the on-disk block header,
    which `_scenario_body` has already consumed; reading them here again was the
    bug that made the first Little Busters run mostly noise.
    """

    def __init__(self, block: bytes, keep_arg_prose: bool = False,
                 text_literal: bool = True) -> None:
        self.cur = Cur(block)
        self.texts: list[bytes] = []
        self.truncated = False
        self.module: int | None = None
        self.func: int | None = None
        # RealLive 2.x (Little Busters!) pushes each line as `40 <id> <raw SJIS>`.
        # RealLive 1.x (ONE) wraps the same bytes in an extra pair of quotes, and
        # its shipped extraction already parses them as quoted strings, so the
        # literal reader can be switched off to reproduce that output exactly.
        self.text_literal = text_literal
        # Little Busters prints its minigame battles, the baseball commentary and
        # its choice buttons through calls whose text is an *argument*
        # (`msg(id, "鈴の攻撃！")`, `select("探してみる")`). Those are dropped by
        # default, which is right for resource names (`BT_KOE_ACA00`) but loses
        # real reader-visible lines. Off by default: other titles keep the old
        # behaviour, and 078 opts in from extract_reallive.py.
        self.keep_arg_prose = keep_arg_prose

    def parse(self) -> list[bytes]:
        self.cur.p = 0
        guard = 0
        try:
            while self.cur.p < len(self.cur.b) and guard < 2_000_000:
                guard += 1
                if not self._read():
                    break
        except (EOFError, IndexError, struct.error):
            # A desynced opcode walk runs off the end; the text found so far is
            # still real, so keep it and let the caller count the truncation.
            self.truncated = True
            return self.texts
        self.truncated = False
        return self.texts

    def _in_call(self) -> bool:
        return self.func is not None

    def _is_msg_fn(self) -> bool:
        return self.module == MESSAGE_MODULE and self.func == MESSAGE_FUNCTION

    def _read(self) -> bool:
        c = self.cur.u8()
        if c == 0x00:
            return False
        if c == 0x0A:
            self.cur.u16()
            return True
        if c == 0x40:
            # `40 <id:u16> <literal>` is how RealLive pushes a dialogue line: the
            # literal is raw Shift-JIS and is *not* delimited by quotes, so it may
            # contain `(`, `)`, `"`, `{`, `}`, `#` as ordinary characters. Letting
            # the generic dispatcher re-scan those bytes derails the block: scene
            # 4444's `『…"(∵)"』` starts an item list, the walk then hits a stray
            # `0x00` 240 bytes later and loses the remaining 5.6 KB of 7.0 KB.
            self.cur.u16()
            if self.text_literal:
                self._text_literal()
            return True
        if c == 0x21:
            self.cur.u16()
            return True
        if c in (0x2C, 0x3F):
            return True
        if c == 0x23:
            self._function_call()
            return True
        if c == 0x24:
            self._expression()
            return True
        if c in (0x5C, 0x61):
            self.cur.u8()
            return True
        if c == 0x28:
            self.cur.p -= 1
            self._item_list(b"(", b")")
            return True
        if c == 0x7B:
            self.cur.p -= 1
            self._item_list(b"{", b"}")
            return True
        if c == 0x22:
            self.cur.p -= 1
            self._quoted_string()
            return True
        self.cur.p -= 1
        self._unquoted_string()
        return True

    def _function_call(self) -> None:
        self.cur.u8()              # type
        self.module = self.cur.u8()
        self.func = self.cur.u16()
        num_args = self.cur.u16()
        self.cur.u8()              # overload
        if self._is_callable_goto():
            pass
        elif self.cur.peek() == 0x28:
            self._item_list(b"(", b")")
        if (self.module, self.func) in ((0x01, 0x0000), (0x01, 0x0001), (0x01, 0x0002),
                                        (0x01, 0x0005), (0x01, 0x0006), (0x01, 0x0007),
                                        (0x01, 0x0010), (0x05, 0x0001), (0x05, 0x0002),
                                        (0x05, 0x0005), (0x05, 0x0006), (0x05, 0x0007)):
            self.cur.i32()
        elif (self.module, self.func) in ((0x01, 0x0003), (0x01, 0x0008),
                                          (0x05, 0x0003), (0x05, 0x0008)):
            self._goto_on(num_args)
        elif (self.module, self.func) in ((0x01, 0x0004), (0x01, 0x0009),
                                          (0x05, 0x0004), (0x05, 0x0009)):
            self._goto_case()
        elif self.module == SELECT_MODULE:
            self._select()
        self.module = self.func = None

    def _is_callable_goto(self) -> bool:
        return (self.module, self.func) in ((0x01, 0x0000), (0x01, 0x0005),
                                            (0x05, 0x0001), (0x05, 0x0005))

    def _goto_on(self, num_args: int) -> None:
        if self.cur.u8() != 0x7B:
            return
        for _ in range(num_args):
            self.cur.i32()
        if self.cur.peek() == 0x7D:
            self.cur.u8()

    def _goto_case(self) -> None:
        if self.cur.u8() != 0x7B:
            return
        while self.cur.peek() != 0x7D and not self.cur.eof():
            if self.cur.u8() != 0x28:
                return
            self._item_list(b"(", b")", open_already_read=True)
            self.cur.i32()
        if self.cur.peek() == 0x7D:
            self.cur.u8()

    def _select(self) -> None:
        if self.cur.peek() != 0x7B:
            return
        self.cur.u8()
        while self.cur.peek() != 0x7D and not self.cur.eof():
            while self.cur.peek() == 0x0A:
                self._read()
            if self.cur.peek() == 0x28:
                self.cur.u8()
                if self.cur.peek() == 0x28:
                    self._item_list(b"(", b")")
                self.cur.u8()
                while self.cur.peek() != 0x29 and not self.cur.eof():
                    self._read()
                if self.cur.peek() == 0x29:
                    self.cur.u8()
            self._string()
            while self.cur.peek() == 0x0A:
                self._read()
        if self.cur.peek() == 0x7D:
            self.cur.u8()

    def _expression(self) -> None:
        var = self.cur.u8()
        if var == 0xC8:
            return
        if var == 0xFF:
            self.cur.i32()
            return
        self._item_list(b"[", b"]")

    def _item_list(self, open_c: bytes, close_c: bytes, open_already_read: bool = False) -> None:
        if not open_already_read:
            if self.cur.u8() != open_c[0]:
                return
        while not self.cur.eof():
            if self.cur.peek() == close_c[0]:
                self.cur.u8()
                return
            if not self._read():
                return

    def _string(self) -> None:
        if self.cur.peek() == 0x22:
            self._quoted_string()
        else:
            self._unquoted_string()

    def _quoted_string(self) -> None:
        start = self.cur.p
        if self.cur.u8() != 0x22:
            return
        while not self.cur.eof():
            b = self.cur.u8()
            if b == 0x5C:
                self.cur.u8()
            elif is_lead_byte(b):
                self.cur.u8()
            elif b == 0x22:
                break
        raw = self.cur.b[start:self.cur.p]
        if not self._in_call() or self._is_msg_fn():
            self.texts.append(raw)
        elif self.keep_arg_prose and looks_like_prose(raw):
            self.texts.append(raw)

    def _unquoted_string(self) -> None:
        start = self.cur.p
        while not self.cur.eof():
            b = self.cur.peek()
            if b in SPECIAL:
                break
            self.cur.u8()
            if is_lead_byte(b):
                self.cur.u8()
        raw = self.cur.b[start:self.cur.p]
        if not raw:
            self.cur.u8()
            return
        if (not self._in_call() or self._is_msg_fn()) and raw != SCENE_END:
            self.texts.append(raw)
        elif self.keep_arg_prose and raw != SCENE_END and looks_like_prose(raw):
            self.texts.append(raw)

    def _text_literal(self) -> None:
        """Consume the raw literal that follows `40 <id:u16>`.

        Evidence (Little Busters EX `SEEN.TXT`, scene 513 after the second-level
        XOR)::

            0a 3e 00                                        line 62
            40 01 00                                        push line #1
            81 79 90 ba ... 81 49 81 76                     【声】「…！」 as raw SJIS
            23 00 03 11 00 00 00 00                         message.show()

        The literal ends where the next statement starts, i.e. at `0x23` (a
        function call), `0x0a` (a line marker) or `0x00` (block end) — never at a
        quote, because the text is not quoted. Scene 4444 carries
        `『…"(∵)"』`: treating the `(`, `)` and `"` inside it as syntax used to
        desynchronise the walk, which then died on a `0x00` 5.6 KB later and lost
        the rest of the block.

        The reader is deliberately conservative so that titles which use `0x40`
        for something else keep the old behaviour: it only consumes the run when
        it starts with at least two Shift-JIS double-byte characters and contains
        no byte that could not appear in Japanese text. Otherwise it consumes
        nothing and the caller's generic dispatch handles the bytes as before.
        """
        b = self.cur.b
        n = len(b)
        p = q = self.cur.p
        sjis = 0
        while q < n:
            c = b[q]
            if c in (0x23, 0x00, 0x0A):
                break
            if is_lead_byte(c) and q + 1 < n and 0x40 <= b[q + 1] <= 0xFC:
                sjis += 1
                q += 2
            elif 0x20 <= c <= 0x7E:
                q += 1
            else:
                return                      # binary: not a text literal
            if q - p > 8192:
                return
        if sjis < 2 or q <= p:
            return                          # empty / quoted / code operand
        self.texts.append(b[p:q])
        self.cur.p = q


def is_lead_byte(b: int) -> bool:
    """Shift-JIS and GBK agree closely enough here: both use 0x81..0xFE."""
    return 0x81 <= b <= 0xFE


def looks_like_prose(raw: bytes) -> bool:
    """Is this literal a line a reader would see, or a resource name?

    Used only when `keep_arg_prose` is on. Little Busters keeps its minigame
    lines and its choice buttons as *arguments*; everything that is an asset
    identifier (`BT_KOE_ACA00`, `,BS_DTA0521`, `BG001N2`) has no kana at all, so
    one hiragana plus a kana-dominated ratio separates the two cleanly.
    """
    s = raw.decode("cp932", "replace").strip().strip('"').strip()
    if len(s) < 3 or "\ufffd" in s:
        return False
    if any(ord(c) < 0x20 for c in s):
        return False
    hira = sum(1 for c in s if "\u3040" <= c <= "\u309f")
    han = sum(1 for c in s if "\u4e00" <= c <= "\u9fff")
    return hira >= 1 and (hira * 2 + han) / len(s) >= 0.3


def pick_encoding(raws: list[bytes]) -> str:
    """Choose CP932 or GBK once for the whole file.

    Per-string choice is wrong: a line made only of a name plus `「……」` has no
    kana to anchor on, so GBK "wins" by turning it into han characters
    (`鈴「……」` -> `亂楅亃乽乧乧乧乿`). Aggregating the whole file makes the signal
    unambiguous — a Japanese release is full of hiragana, and a Chinese patch read
    as CP932 is full of halfwidth katakana.
    """
    blob = b"".join(raws)
    stats = {}
    for enc in ("cp932", "gbk"):
        s = blob.decode(enc, "replace")
        n = max(len(s), 1)
        hira = sum(1 for c in s if "\u3040" <= c <= "\u309f")
        han = sum(1 for c in s if "\u4e00" <= c <= "\u9fff")
        half = sum(1 for c in s if "\uff61" <= c <= "\uff9f")
        bad = s.count("\ufffd")
        stats[enc] = (hira * 4 + han - half * 6 - bad * 20) / n
    best = max(stats, key=lambda k: stats[k])
    return best


def decode_with(raw: bytes, enc: str) -> str:
    return raw.decode(enc, "replace")


def read_toc(data: bytes, limit: int = 10000) -> list[tuple[int, int]]:
    out = []
    for i in range(min(limit, len(data) // 8)):
        offs, ln = struct.unpack_from("<ii", data, i * 8)
        out.append((offs, ln))
    return out


def read_seen(path: str | Path, xor2: list[tuple[tuple[int, ...], int, int]] | None = None) -> list[tuple[int, bytes]]:
    data = Path(path).read_bytes()
    scenes = []
    for idx, (offs, ln) in enumerate(read_toc(data)):
        if offs <= 0 or ln <= 0 or offs + ln > len(data):
            continue
        got = _scenario_body(data[offs:offs + ln])
        if got is None:
            continue
        body, _start = got
        if xor2:
            body = _apply_xor2(body, xor2)
        scenes.append((idx, body))
    return scenes


def _apply_xor2(buf: bytes, keys: list[tuple[tuple[int, ...], int, int]]) -> bytes:
    b = bytearray(buf)
    for key, offset, length in keys:
        for i in range(length):
            p = offset + i
            if p < len(b):
                b[p] ^= key[i % 16]
    return bytes(b)


def scene_texts(body: bytes, enc: str = "cp932", keep_arg_prose: bool = False) -> list[str]:
    raw = ScenarioParser(body, keep_arg_prose=keep_arg_prose).parse()
    out = []
    for r in raw:
        s = decode_with(r, enc).strip().strip('"')
        if not s:
            continue
        out.append(s)
    return out
