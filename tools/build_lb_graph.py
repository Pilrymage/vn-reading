#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Decompile 078-Little Busters! EX's `SEEN.TXT` far enough to see the graph.

`engine_reallive.ScenarioParser` walks the bytecode only to collect text, and
deliberately skips every jump operand. For a tree build we need exactly those
operands: `goto`/`gotoif`/`gotoon`/`gotocase`/`gosub` scene numbers, plus every
string literal in the block (variable names such as `$LB_route` live in those
strings, and they are what a route flag looks like on RealLive).

This module is read-only: it never writes the record file.
"""
from __future__ import annotations

import struct
from pathlib import Path

from engine_reallive import (
    SECOND_XOR, Cur, _apply_xor2, _scenario_body, is_lead_byte,
)

SEEN = Path(r"F:\Galgame\_extract\078-Little Busters\Little Busters! EX\SEEN.TXT")

GOTO_FUNCS = {(0x01, 0x0000), (0x01, 0x0005), (0x05, 0x0001), (0x05, 0x0005)}
GOTOIF_FUNCS = {(0x01, 0x0001), (0x01, 0x0002), (0x01, 0x0006), (0x01, 0x0007),
                (0x05, 0x0002), (0x05, 0x0006), (0x05, 0x0007),
                (0x06, 0x0000), (0x06, 0x0002), (0x06, 0x0006), (0x06, 0x0007)}
GOTOON_FUNCS = {(0x01, 0x0003), (0x01, 0x0008), (0x05, 0x0003), (0x05, 0x0008),
                (0x06, 0x0003), (0x06, 0x0008)}
GOTOCASE_FUNCS = {(0x01, 0x0004), (0x01, 0x0009), (0x05, 0x0004), (0x05, 0x0009),
                  (0x06, 0x0004), (0x06, 0x0009)}
GOSUB_FUNCS = {(0x01, 0x0010), (0x06, 0x0010)}
SPECIAL = set(b"\x00\n!@,?#$\\a(){}[]")
SCENE_END = bytes([0x82, 0x72, 0x82, 0x85, 0x82, 0x85, 0x82, 0x8E, 0x82, 0x64,
                   0x82, 0x8E, 0x82, 0x84]) + b"\xff" * 32


class EdgeWalker:
    """Same opcode walk as ScenarioParser, but keeping jump targets and strings."""

    def __init__(self, block: bytes) -> None:
        self.cur = Cur(block)
        self.strings: list[bytes] = []      # every literal, in order
        self.texts: list[bytes] = []        # the ones the book keeps
        self.edges: list[tuple[str, int]] = []   # (kind, scene)
        self.calls: list[tuple[int, int]] = []   # (module, func) of any call
        self.args: list[tuple[tuple[int, int], bytes]] = []   # raw "(...)" bytes
        self.trace: list[tuple[str, tuple[int, int] | None, bytes]] = []
        self.module: int | None = None
        self.func: int | None = None

    # -- shared plumbing ---------------------------------------------------
    def _in_call(self) -> bool:
        return self.func is not None

    def _is_msg_fn(self) -> bool:
        return self.module == 0x03 and self.func == 0x0070

    def _record_str(self, raw: bytes) -> None:
        self.strings.append(raw)
        if (not self._in_call() or self._is_msg_fn()) and raw != SCENE_END:
            self.texts.append(raw)

    def parse(self) -> None:
        self.cur.p = 0
        guard = 0
        try:
            while self.cur.p < len(self.cur.b) and guard < 3_000_000:
                guard += 1
                if not self._read():
                    break
        except (EOFError, IndexError, struct.error):
            pass

    def _read(self) -> bool:
        c = self.cur.u8()
        if c == 0x00:
            return False
        if c == 0x0A:
            self.cur.u16()
            return True
        if c in (0x21, 0x40):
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
        self.cur.u8()                     # type
        self.module = self.cur.u8()
        self.func = self.cur.u16()
        num_args = self.cur.u16()
        self.cur.u8()                     # overload
        key = (self.module, self.func)
        self.calls.append(key)
        callable_goto = key in GOTO_FUNCS
        if not callable_goto and self.cur.peek() == 0x28:
            start = self.cur.p
            self._item_list(b"(", b")")
            self.args.append((key, self.cur.b[start:self.cur.p]))
            self.trace.append(("call", key, self.cur.b[start:self.cur.p]))
        if key in GOTO_FUNCS:
            self.edges.append(("goto", self.cur.i32()))
        elif key in GOSUB_FUNCS:
            self.edges.append(("gosub", self.cur.i32()))
        elif key in GOTOIF_FUNCS:
            self.edges.append(("gotoif", self.cur.i32()))
        elif key in GOTOON_FUNCS:
            self._goto_on(num_args, "gotoon")
        elif key in GOTOCASE_FUNCS:
            self._goto_case()
        elif self.module == 0x02:
            self._select()
        self.module = self.func = None

    def _goto_on(self, num_args: int, kind: str) -> None:
        if self.cur.u8() != 0x7B:
            return
        for _ in range(num_args):
            self.edges.append((kind, self.cur.i32()))
        if self.cur.peek() == 0x7D:
            self.cur.u8()

    def _goto_case(self) -> None:
        if self.cur.u8() != 0x7B:
            return
        while self.cur.peek() != 0x7D and not self.cur.eof():
            if self.cur.u8() != 0x28:
                return
            self._item_list(b"(", b")", open_already_read=True)
            self.edges.append(("gotocase", self.cur.i32()))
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
        self._record_str(self.cur.b[start:self.cur.p])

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
        self._record_str(raw)


def toc(data: bytes) -> list[tuple[int, int, int]]:
    out = []
    for i in range(min(10000, len(data) // 8)):
        offs, ln = struct.unpack_from("<ii", data, i * 8)
        if 0 < offs and 0 < ln and offs + ln <= len(data):
            out.append((i, offs, ln))
    return out


def walk_all(path: Path = SEEN) -> dict[int, EdgeWalker]:
    data = path.read_bytes()
    out = {}
    for idx, offs, ln in toc(data):
        got = _scenario_body(data[offs:offs + ln])
        body = got[0]
        body = _apply_xor2(body, SECOND_XOR["LBEX"])
        w = EdgeWalker(body)
        w.parse()
        out[idx] = w
    return out


if __name__ == "__main__":
    import argparse
    import collections

    ap = argparse.ArgumentParser()
    ap.add_argument("--hist", action="store_true", help="call histogram")
    ap.add_argument("--flags", action="store_true", help="non-prose strings (variable names)")
    ap.add_argument("--scene-args", action="store_true",
                    help="calls whose integer args fall in the scene-number range")
    ap.add_argument("--scene", type=int, nargs="*", help="dump one scene")
    ap.add_argument("--tail", type=int, nargs=2, metavar=("SCENE", "N"))
    ap.add_argument("--served", action="store_true",
                    help="how many scenes reference each TOC index as a raw i32")
    args = ap.parse_args()

    w = walk_all()
    scenes = sorted(w)
    print("scenes:", len(scenes), scenes[0], "..", scenes[-1])
    kinds: dict[str, int] = {}
    for idx in scenes:
        for kind, _tgt in w[idx].edges:
            kinds[kind] = kinds.get(kind, 0) + 1
    print("edges:", kinds)

    if args.hist:
        cnt = collections.Counter()
        for idx in scenes:
            cnt.update(w[idx].calls)
        print(f"calls total={sum(cnt.values())} distinct={len(cnt)}")
        for (m, f), n in cnt.most_common(60):
            print(f"  module=0x{m:02x} func=0x{f:04x}  n={n}")

    if args.flags:
        # strings that were dropped from the book are the ones carrying syntax:
        # variable names, scene ids, command-ish tokens.
        seen = collections.Counter()
        for idx in scenes:
            book = set(w[idx].texts)
            for s in w[idx].strings:
                if s in book:
                    continue
                try:
                    t = s.decode("cp932")
                except UnicodeDecodeError:
                    t = repr(s)
                if t.strip():
                    seen[t] += 1
        print(f"non-prose strings: {len(seen)} distinct")
        for t, n in seen.most_common(80):
            print(f"  {n:5d}  {t!r}")

    if args.scene_args:
        lo, hi = scenes[0], scenes[-1]
        hits = collections.Counter()
        for idx in scenes:
            for key, raw in w[idx].args:
                for off in range(len(raw) - 4):
                    v = struct.unpack_from("<i", raw, off)[0]
                    if lo <= v <= hi:
                        hits[(key, off)] += 1
        print(f"args carrying a value in [{lo},{hi}]: {sum(hits.values())}")
        for (m, f), n in hits.most_common(30):
            print(f"  module=0x{m:02x} func=0x{f:04x}")

    if args.scene:
        for s in args.scene:
            walker = w[s]
            print(f"--- scene {s}: calls={len(walker.calls)} args={len(walker.args)} "
                  f"strings={len(walker.strings)} texts={len(walker.texts)}")
            print("  calls:", collections.Counter(walker.calls).most_common(15))
            print("  args[0:15]:", [(hex(m) + ":" + hex(f), r[:40]) for (m, f), r in
                                    walker.args[:15]])
            for (m, f), raw in walker.args[:40]:
                try:
                    t = raw.decode("cp932")
                except UnicodeDecodeError:
                    t = repr(raw)
                print(f"    {m:02x}:{f:04x} {t!r}")

    if args.tail:
        s, n = args.tail
        walker = w[s]
        print(f"--- scene {s} last {n} calls with args ---")
        # args were collected in stream order, interleaved with jump operands;
        # re-walk keeping order to line up calls and arguments.
        for kind, key, raw in walker.trace[-n:]:
            if key is None:
                print(f"  [{kind}] {raw}")
                continue
            try:
                t = raw.decode("cp932") if raw else ""
            except UnicodeDecodeError:
                t = repr(raw)
            print(f"  {key[0]:02x}:{key[1]:04x} {t}")

