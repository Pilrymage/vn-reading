#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Faithful Python port of the KiriKiri "cxdec" content filter (EarlyDynamicXcode).

Source of truth: `F:\\Galgame\\_extract\\068-11 Eyes\\11eyes\\补丁\\解密补丁\\xp3filter.tjs`
(the bcrypt/汉化 "解密补丁" that lets a stock krkr2 runtime read the protected archive).
That script is a *complete* reimplementation of the engine-side CXDEC filter, so we
can lift the algorithm verbatim instead of reverse engineering the PE:

    EncryptionControlBlock : 1024 x u32  (from a 4096-byte control block, LE)
    xcode_rand()           : LCG 1103515245*seed+12345, out = s ^ (s<<16) ^ (s>>16)
    xcode_building(index)  : 128 lanes, 5 nested stages, byte-slot budget 128
    xcode_execute(xcode,arg) : tiny 17-op VM (NOT..IMUL, interlace, ECB table)
    cxdec_decode(hash,off,buf,len) :
        bondary = (hash & 0x1EB) + 0x1EF
        region [0,bondary)  -> __cxdec_decode(hash, ...)
        region [bondary,..) -> __cxdec_decode((hash>>16)^hash, ...)
    __cxdec_decode(hash,off,buf,len) :
        ret0, ret1 = execute(hash), execute(hash ^ 0xFFFFFFFF)
        key_8 = (ret0>>8)&0xFF ; key_9 = (ret0>>16)&0xFF ; key_10 = ret0 & 0xFF
        key1 = ret1>>16 ; key2 = ret1 & 0xFFFF
        if key1 == key2: key2 += 1
        if key_10 == 0 : key_10 = 1
        buf[key2] ^= key_9 ; buf[key1] ^= key_8 ; buf ^= key_10   (whole region)

The two single-byte flips happen *before* the whole-region XOR, so the net effect at
those positions is `^ (key_10 ^ key_8|9)`.

Only `hash` (per-file, from the XP3 index) and the control block are game specific.
"""
from __future__ import annotations

import re
import struct
from pathlib import Path

# ---------------------------------------------------------------- xcode opcodes
OP_MOV_VAL = 0
OP_MOV_REG = 1
OP_NOT = 2
OP_NEG = 3
OP_INC = 4
OP_DEC = 5
OP_ADD_VAL = 6
OP_SUB_VAL = 7
OP_XOR_VAL = 8
OP_ADD_REG = 9
OP_SUB_REG = 10
OP_PUSH = 11
OP_POP = 12
OP_SHR_REG = 13
OP_SHL_REG = 14
OP_IMUL_REG = 15
OP_LOAD_ARG = 16
OP_INTERLACE = 79
OP_TABLE_ECB = 80

M32 = 0xFFFFFFFF


class CxdecTjs:
    """ECB + lane programs; `decrypt()` mirrors cxdec_decode()."""

    def __init__(self, control_words: list[int], source: str = ""):
        if len(control_words) != 1024:
            raise ValueError(f"control block must be 1024 u32, got {len(control_words)}")
        self.ecb = [c & M32 for c in control_words]
        self.source = source
        self._lanes: dict[int, list[tuple]] = {}

    # ---- construction -----------------------------------------------------
    @classmethod
    def from_block_bytes(cls, blob: bytes, source: str = "") -> "CxdecTjs":
        """4096 raw LE bytes -> 1024 u32 control words."""
        if len(blob) < 4096:
            raise ValueError(f"control block too short: {len(blob)}")
        words = list(struct.unpack_from("<1024I", blob, 0))
        return cls(words, source)

    @classmethod
    def from_tjs(cls, path: str | Path) -> "CxdecTjs":
        """Scrape `var tempBlock = [0x.., ...]` out of an xp3filter.tjs."""
        text = Path(path).read_text(encoding="utf-8", errors="replace")
        m = re.search(r"tempBlock\s*=\s*\[(.*?)\];", text, re.S)
        if not m:
            raise ValueError(f"no tempBlock array in {path}")
        vals = [int(x, 16) for x in re.findall(r"0x([0-9A-Fa-f]{2})", m.group(1))]
        if len(vals) != 4096:
            raise ValueError(f"tempBlock has {len(vals)} bytes, expected 4096")
        return cls.from_block_bytes(bytes(vals), source=str(path))

    # ---- LCG --------------------------------------------------------------
    def _rand(self) -> int:
        seed = self._seed
        self._seed = (1103515245 * seed + 12345) & M32
        return (self._seed ^ (seed << 16) ^ (seed >> 16)) & M32

    # ---- program builder (xcode_building*) --------------------------------
    def _build_lane(self, index: int) -> list[tuple]:
        self._seed = index
        for stage in (5, 4, 3, 2, 1):
            prog: list[tuple] = [("count", 9)]  # TJS: var xcode = [5 + 4]
            if self._stage1(prog, stage) and prog[0][1] + 5 + 1 <= 128:
                break
        return prog

    def _push(self, prog, n: int, inst: tuple) -> bool:
        prog[0] = ("count", prog[0][1] + n)
        if prog[0][1] > 128:
            return False
        prog.append(inst)
        return True

    def _first_stage(self, prog) -> bool:
        r = self._rand() % 3
        if r == 2:
            prog[0] = ("count", prog[0][1] + 7)
            if prog[0][1] > 128:
                return False
            word = self.ecb[self._rand() & 0x3FF]
            return self._push(prog, 4, (OP_MOV_VAL, word))
        if r == 0:
            prog[0] = ("count", prog[0][1] + 1)
            if prog[0][1] > 128:
                return False
            return self._push(prog, 4, (OP_MOV_VAL, self._rand()))
        return self._push(prog, 2, (OP_LOAD_ARG,))

    def _stage0(self, prog, stage: int) -> bool:
        if stage == 1:
            return self._first_stage(prog)
        stage -= 1
        if self._rand() & 1:
            if not self._stage1(prog, stage):
                return False
        else:
            if not self._stage0(prog, stage):
                return False
        r = self._rand() & 7
        if r == 7:
            return self._push(prog, 2, (OP_NOT,))
        if r == 6:
            return self._push(prog, 2, (OP_NEG,))
        if r == 2:
            return self._push(prog, 1, (OP_INC,))
        if r == 0:
            return self._push(prog, 1, (OP_DEC,))
        if r == 5:
            return self._push(prog, 21, (OP_INTERLACE,))
        if r == 1:
            prog[0] = ("count", prog[0][1] + 1)
            if prog[0][1] > 128:
                return False
            return self._push(prog, 4, (OP_XOR_VAL, self._rand()))
        if r == 4:
            prog[0] = ("count", prog[0][1] + 1)
            if prog[0][1] > 128:
                return False
            if self._rand() & 1:
                return self._push(prog, 4, (OP_ADD_VAL, self._rand()))
            return self._push(prog, 4, (OP_SUB_VAL, self._rand()))
        # r == 3
        return self._push(prog, 13, (OP_TABLE_ECB,))

    def _stage1(self, prog, stage: int) -> bool:
        if stage == 1:
            return self._first_stage(prog)
        stage -= 1
        if not self._push(prog, 1, (OP_PUSH,)):
            return False
        if self._rand() & 1:
            if not self._stage1(prog, stage):
                return False
        else:
            if not self._stage0(prog, stage):
                return False
        if not self._push(prog, 2, (OP_MOV_REG,)):
            return False
        if self._rand() & 1:
            if not self._stage1(prog, stage):
                return False
        else:
            if not self._stage0(prog, stage):
                return False
        r = self._rand() % 6
        if r == 2:
            ok = self._push(prog, 2, (OP_ADD_REG,))
        elif r == 3:
            ok = self._push(prog, 2, (OP_SUB_REG,))
        elif r == 4:
            ok = self._push(prog, 2, (OP_NEG,)) and self._push(prog, 2, (OP_ADD_REG,))
        elif r == 5:
            ok = self._push(prog, 3, (OP_IMUL_REG,))
        elif r == 1:
            ok = self._push(prog, 9, (OP_SHL_REG,))
        else:
            ok = self._push(prog, 9, (OP_SHR_REG,))
        if not ok:
            return False
        return self._push(prog, 1, (OP_POP,))

    # ---- VM ---------------------------------------------------------------
    def lane(self, index: int) -> list[tuple]:
        prog = self._lanes.get(index)
        if prog is None:
            prog = self._build_lane(index)
            self._lanes[index] = prog
        return prog

    def execute(self, index: int, arg: int) -> int:
        prog = self.lane(index)
        reg = 0
        reg2 = 0
        stack: list[int] = []
        for inst in prog[1:]:
            op = inst[0]
            if op == OP_MOV_VAL:
                reg = inst[1]
            elif op == OP_LOAD_ARG:
                reg = arg
            elif op == OP_MOV_REG:
                reg2 = reg
            elif op == OP_NOT:
                reg ^= M32
            elif op == OP_NEG:
                reg = (-reg) & M32
            elif op == OP_INC:
                reg = (reg + 1) & M32
            elif op == OP_DEC:
                reg = (reg - 1) & M32
            elif op == OP_ADD_VAL:
                reg = (reg + inst[1]) & M32
            elif op == OP_SUB_VAL:
                reg = (reg - inst[1]) & M32
            elif op == OP_XOR_VAL:
                reg ^= inst[1]
            elif op == OP_ADD_REG:
                reg = (reg + reg2) & M32
            elif op == OP_SUB_REG:
                reg = (reg - reg2) & M32
            elif op == OP_PUSH:
                stack.append(reg2)
            elif op == OP_POP:
                reg2 = stack.pop()
            elif op == OP_SHR_REG:
                reg = (reg & M32) >> (reg2 & 0xF)
            elif op == OP_SHL_REG:
                reg = (reg << (reg2 & 0xF)) & M32
            elif op == OP_IMUL_REG:
                reg = (reg * reg2) & M32
            elif op == OP_TABLE_ECB:
                reg = self.ecb[reg & 0x3FF]
            elif op == OP_INTERLACE:
                reg = ((reg & 0xAAAAAAAA) >> 1) | ((reg & 0x55555555) << 1)
            else:
                raise ValueError(f"bad op {op}")
        return reg & M32

    def keys(self, h: int) -> tuple[int, int, int, int, int]:
        a = self.execute(h & 0x7F, h >> 7)
        b = self.execute(h & 0x7F, (h >> 7) ^ M32)
        key_8 = (a >> 8) & 0xFF
        key_9 = (a >> 16) & 0xFF
        key_10 = a & 0xFF
        key1 = b >> 16
        key2 = b & 0xFFFF
        if key1 == key2:
            key2 = (key2 + 1) & 0xFFFF
        if key_10 == 0:
            key_10 = 1
        return key_8, key_9, key_10, key1, key2

    # ---- decode -----------------------------------------------------------
    def _region(self, h: int, offset: int, buf: bytearray) -> None:
        ln = len(buf)
        if not ln:
            return
        key_8, key_9, key_10, key1, key2 = self.keys(h)
        if offset <= key2 < offset + ln:
            buf[key2 - offset] ^= key_9
        if offset <= key1 < offset + ln:
            buf[key1 - offset] ^= key_8
        if key_10 != 0:
            table = bytes(b ^ key_10 for b in range(256))
            buf[:] = buf.translate(table)

    def decrypt(self, data: bytes, source_hash: int) -> bytes:
        buf = bytearray(data)
        bondary = (source_hash & 0x1EB) + 0x1EF
        if len(buf) > bondary:
            first = bytearray(buf[:bondary])
            self._region(source_hash, 0, first)
            buf[:bondary] = first
            second = bytearray(buf[bondary:])
            self._region((source_hash >> 16) ^ source_hash, bondary, second)
            buf[bondary:] = second
        else:
            self._region(source_hash, 0, buf)
        return bytes(buf)
