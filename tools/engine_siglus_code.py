#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""SiglusEngine scene bytecode walker (`.ss` compiled form).

Opcode table and field order come from xmoezzz/siglus_rs
`crates/siglus_ss_decompiler/src/{constants,disasm}.rs`:

    0x00 NONE                       0x01 NL      i32 line
    0x02 PUSH  i32 form, i32 value  0x03 POP     i32 form
    0x04 COPY  i32 form             0x05 PROPERTY      0x06 COPY_ELM
    0x07 DEC_PROP i32,i32           0x08 ELM_POINT     0x09 ARG
    0x10 GOTO i32                   0x11 GOTO_TRUE i32 0x12 GOTO_FALSE i32
    0x13 GOSUB i32 + argforms       0x14 GOSUBSTR i32 + argforms
    0x15 RETURN + argforms          0x16 EOF
    0x20 ASSIGN i32,i32,i32         0x21 OPERATE_1 i32,u8
    0x22 OPERATE_2 i32,i32,u8       0x30 COMMAND i32 arg_id + argforms
                                         + i32 named_cnt + named_ids + i32 ret
    0x31 TEXT i32 read_flag         0x32 NAME          0x33/0x34 SEL_BLOCK

`PUSH` with `form == 20 (FM_STR)` pushes a reference to the scene string table;
`TEXT` pops it and displays it (that is one message line), `NAME` pops it and sets
the speaker name for the following lines.  String lists inside `argforms` use
`form == -1 (FM_LIST)` followed by a nested count.
"""
from __future__ import annotations

import struct

CD_NONE = 0x00
CD_NL = 0x01
CD_PUSH = 0x02
CD_POP = 0x03
CD_COPY = 0x04
CD_PROPERTY = 0x05
CD_COPY_ELM = 0x06
CD_DEC_PROP = 0x07
CD_ELM_POINT = 0x08
CD_ARG = 0x09
CD_GOTO = 0x10
CD_GOTO_TRUE = 0x11
CD_GOTO_FALSE = 0x12
CD_GOSUB = 0x13
CD_GOSUBSTR = 0x14
CD_RETURN = 0x15
CD_EOF = 0x16
CD_ASSIGN = 0x20
CD_OPERATE_1 = 0x21
CD_OPERATE_2 = 0x22
CD_COMMAND = 0x30
CD_TEXT = 0x31
CD_NAME = 0x32
CD_SEL_BLOCK_START = 0x33
CD_SEL_BLOCK_END = 0x34

FM_VOID = 0
FM_INT = 10
FM_INTLIST = 11
FM_STR = 20
FM_STRLIST = 21
FM_LABEL = 30
FM_LIST = -1


class CodeError(RuntimeError):
    pass


class _Reader:
    def __init__(self, buf: bytes, pos: int = 0):
        self.buf = buf
        self.pos = pos

    def u8(self) -> int:
        if self.pos + 1 > len(self.buf):
            raise CodeError("eof")
        v = self.buf[self.pos]
        self.pos += 1
        return v

    def i32(self) -> int:
        if self.pos + 4 > len(self.buf):
            raise CodeError("eof")
        v = struct.unpack_from("<i", self.buf, self.pos)[0]
        self.pos += 4
        return v

    def argforms(self) -> list:
        n = self.i32()
        if n < 0 or n > 4096:
            raise CodeError(f"bad argform count {n}")
        out = []
        for _ in range(n):
            out.append(self.argform())
        out.reverse()
        return out

    def argform(self):
        form = self.i32()
        if form == FM_LIST:
            return self.argforms()
        return form


class Event:
    __slots__ = ("kind", "value", "read_flag", "speaker", "gap", "name_flag")

    def __init__(self, kind: str, value=None, read_flag: int = 0,
                 speaker: int | None = None, gap: int = -1, name_flag: int | None = None):
        self.kind = kind
        self.value = value
        self.read_flag = read_flag
        self.speaker = speaker      # string index of the paired CD_NAME, if any
        self.gap = gap              # instruction distance NAME -> TEXT
        self.name_flag = name_flag  # int arg of the message command before the TEXT

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Event({self.kind},{self.value!r},spk={self.speaker},nf={self.name_flag})"


# A dialogue line compiles to `PUSH FM_STR <name>; 0x32 NAME; ... 0x31 TEXT`, with
# the message code that follows the NAME being up to a dozen instructions long
# (NL / ELM_POINT / PUSH / COMMAND / PUSH <text>).  The name-definition block at
# the top of a scene emits dozens of extra 0x32 that never reach a TEXT, so the
# pairing has to be distance-bounded instead of "last name wins".
NAME_WINDOW = 16
GAP_HISTOGRAM: dict[int, int] = {}
# Scratch for the "message command carries a name-flag id" hypothesis: the last
# integer pushed, and the integer that went into the most recent COMMAND.
_CTX: dict[str, int | None] = {"int": None, "cmd_int": None}
# Label id of the jump instruction just decoded (reset before every step).
_last_goto: dict[str, int] = {}


def walk(code: bytes, limit: int = 0, entries: list[int] | None = None,
         labels: list[int] | None = None) -> list[Event]:
    """Walk the bytecode following control flow, resynchronising on labels.

    A dialogue line compiles to `PUSH FM_STR <name>; 0x32 NAME; ...; 0x31 TEXT`,
    and the compiler routinely puts a `0x10 GOTO` right after the NAME that jumps
    into the shared message block holding the TEXT.  A pure linear sweep therefore
    loses the pairing (`NAME` ends one segment, `TEXT` starts another).  This
    walker follows `GOTO` to `label_list[label]` and keeps one instruction counter
    across the whole traversal, so `NAME -> TEXT` adjacency survives the jump.

    Conditional branches queue their target and continue down the fallthrough;
    `RETURN` / `EOF` / an unknown opcode end the path and the walker resumes at the
    next queued or compiler-label offset.
    """
    starts = sorted({0, *[o for o in (entries or []) if 0 <= o < len(code)]})
    lab = list(labels or [])
    events: list[Event] = []
    visited: set[int] = set()
    seq = 0
    pending: tuple[int, int] | None = None          # (string index, instruction seq)

    def target_of(label_id: int) -> int | None:
        if 0 <= label_id < len(lab):
            off = lab[label_id]
            if 0 <= off < len(code):
                return off
        return None

    for start in starts:
        if start in visited:
            continue
        stack: list[tuple[str, object]] = []
        deferred: list[int] = []
        cur: int | None = start
        while cur is not None:
            if 0 < limit < len(events):
                return events
            if cur in visited or cur >= len(code):
                cur = deferred.pop() if deferred else None
                continue
            r = _Reader(code, cur)
            here = cur
            try:
                op = r.u8()
            except CodeError:
                cur = deferred.pop() if deferred else None
                continue
            seq += 1
            before = len(events)
            _last_goto.clear()
            try:
                terminal = _step(r, op, stack, events, here)
            except CodeError:
                cur = deferred.pop() if deferred else None
                continue
            visited.add(here)
            nxt = r.pos
            for ev in events[before:]:
                if ev.kind == "name":
                    pending = (ev.value, seq)
                elif ev.kind == "text":
                    if pending is not None and seq - pending[1] <= NAME_WINDOW:
                        ev.speaker = pending[0]
                        ev.gap = seq - pending[1]
                        GAP_HISTOGRAM[ev.gap] = GAP_HISTOGRAM.get(ev.gap, 0) + 1
                    else:
                        ev.speaker = None
            if op == CD_GOTO:
                tgt = target_of(_last_goto["label"]) if _last_goto else None
                if tgt is None:
                    stack = []
                cur = tgt if tgt is not None else (deferred.pop() if deferred else None)
            elif op in (CD_GOTO_TRUE, CD_GOTO_FALSE, CD_GOSUB, CD_GOSUBSTR):
                if _last_goto:
                    tgt = target_of(_last_goto["label"])
                    if tgt is not None:
                        deferred.append(tgt)
                cur = nxt
            elif terminal:
                stack = []
                cur = deferred.pop() if deferred else None
            else:
                cur = nxt
    return events


class UnknownOpcode(CodeError):
    pass


_OP_SIZES_SAFE = set()


def _step(r: _Reader, op: int, stack: list, events: dict, here: int) -> bool:
    """Decode one instruction.  Returns True when the path ends here."""
    if op == CD_NONE:
        return False
    if op == CD_NL:
        r.i32()
        return False
    if op == CD_PUSH:
        form = r.i32()
        value = r.i32()
        if form == FM_STR:
            stack.append(("str", value))
        elif form == FM_INT:
            stack.append(("int", value))
            _CTX["int"] = value
        else:
            stack.append(("other", value))
        return False
    if op == CD_POP:
        r.i32()
        if stack:
            stack.pop()
        return False
    if op == CD_COPY:
        r.i32()
        stack.append(("other", None))
        return False
    if op == CD_PROPERTY:
        stack.append(("other", None))
        return False
    if op == CD_COPY_ELM:
        if stack:
            stack.pop()
        stack.append(("other", None))
        return False
    if op == CD_DEC_PROP:
        r.i32(); r.i32()
        stack.append(("other", None))
        return False
    if op == CD_ELM_POINT:
        if stack:
            stack.pop()
        stack.append(("other", None))
        return False
    if op == CD_ARG:
        return False
    if op in (CD_GOTO, CD_GOTO_TRUE, CD_GOTO_FALSE):
        _last_goto["label"] = r.i32()
        return op == CD_GOTO
    if op in (CD_GOSUB, CD_GOSUBSTR):
        _last_goto["label"] = r.i32()
        forms = r.argforms()
        for _ in forms:
            if stack:
                stack.pop()
        stack.append(("other", None))
        return False
    if op == CD_RETURN:
        forms = r.argforms()
        for _ in forms:
            if stack:
                stack.pop()
        return True
    if op == CD_EOF:
        return True
    if op == CD_ASSIGN:
        r.i32(); r.i32(); r.i32()
        if stack:
            stack.pop()
        stack.append(("other", None))
        return False
    if op == CD_OPERATE_1:
        r.i32(); r.u8()
        if stack:
            stack.pop()
        stack.append(("other", None))
        return False
    if op == CD_OPERATE_2:
        r.i32(); r.i32(); r.u8()
        for _ in range(2):
            if stack:
                stack.pop()
        stack.append(("other", None))
        return False
    if op == CD_COMMAND:
        r.i32()
        forms = r.argforms()
        for _ in forms:
            if stack:
                stack.pop()
        named = r.i32()
        if named < 0 or named > 4096:
            raise CodeError(f"bad named count {named}")
        for _ in range(named):
            r.i32()
        r.i32()
        _CTX["cmd_int"] = _CTX["int"]
        _CTX["int"] = None
        stack.append(("other", None))
        return False
    if op == CD_TEXT:
        read_flag = r.i32()
        if stack:
            kind, val = stack.pop()
            if kind == "str":
                events.append(Event("text", val, read_flag, name_flag=_CTX.get("cmd_int")))
        return False
    if op == CD_NAME:
        if stack:
            kind, val = stack.pop()
            if kind == "str":
                events.append(Event("name", val))
        return False
    if op in (CD_SEL_BLOCK_START, CD_SEL_BLOCK_END):
        return False
    raise UnknownOpcode(f"unknown opcode 0x{op:02X} at 0x{here:X}")
