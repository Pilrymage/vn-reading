#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Kira Kira (BGI / Ethornell, 2007 build) compiled-script reader.

The 217 scripts inside `data01000.arc` decompress (see `engine_arc_dsc.py`) to
a *headerless* `BurikoCompiledScriptVer1.00` bytecode blob: this 2007 build
does **not** carry the `BurikoCompiledScriptVer1.00` magic string, so the
layout has to be recovered structurally.  Everything below was verified by
byte-level probes (see `scratch/kk_*.py`):

  * words are little-endian u32;
  * `0x28` = first statement offset when the header is 0x28 bytes
    (script name string table begins right before `"<name>.bss\0"`);
  * the string table starts at the first byte of `"<name>.bss\0"`, and every
    statement is terminated by the two-word footer `(0x7F, bss_ptr)` -- that
    footer is what makes reliable statement splitting possible;
  * inside one statement the first word is the source line number, then:
        `0x00 <i32>`            push integer
        `0x03 <abs string off>` push string (absolute offset in this blob)
        `0x3F <argc> <fn>`      call builtin `fn` with `argc` stack arguments
        anything else            bare opcode (1 word)
  * `0x00 .. 0x3F` singles that matter here are pure opcodes (see the `OP_*`
    constants); the two that a reader must not mistake for pushes are
    `OP_JUMP` (0x01) and the condition tails (0x18 / 0x19), which is why
    `0x01` is decoded as `("jump", addr)` at *statement* granularity only.

Builtins that carry story semantics (counted over all 217 scripts):

    0x140 (320) 15,018 speech / 20,790 narration lines -> message
    0x1B2 (434) 13,791            speaker label for the next message
    0x0F0 (240)    214            call script (the dispatchers are built from it)
    0x280 (640)    751            set background (image id string)
    0x281 (641)    469            set background + mask
    0x284 (644)     61            set background (variant used on route ends)
    0x2C0 (704)  5,057            show character sprite
    0x170 (368)     17            show select menu (options are `push str / 0x09`)
    0x0E0 (224)     26            set story flag
    0x1BF (447)      4            play movie (ending movies)
"""
from __future__ import annotations

import struct
from typing import Any, Iterator

BSS_TAG = b".bss\x00"
HEADER_SIZE = 0x28

# one-word opcodes
OP_PUSH_INT = 0x00
OP_PUSH_STR = 0x03
OP_JUMP = 0x01
OP_CALL = 0x3F
OP_MENU_OPTION = 0x09  # marks the preceding pushed string as one select option
OP_SPEAKER_LABEL = 0x1B2
OP_COND_TAIL = 0x19

# builtins
FN_MESSAGE = 0x140
FN_SPEAKER = 0x1B2
FN_JUMP = 0x0F0
FN_MENU = 0x170
FN_MENU_RESULT = 0x170
FN_SET_FLAG = 0x0E0
FN_MOVIE = 0x1BF
FN_SCRIPT_NAME = 0x1B4
BG_FUNCS = (0x280, 0x281, 0x284)
SPRITE_FUNCS = (0x2C0,)
CG_FUNCS = BG_FUNCS
MENU_OPTION_OP = OP_MENU_OPTION


def string_table_offset(blob: bytes) -> int | None:
    """Offset of `"<script>.bss\0"`, i.e. the first byte of the string table."""
    idx = blob.find(BSS_TAG)
    if idx < 0:
        return None
    return blob.rfind(b"\x00", 0, idx) + 1


def string_at(blob: bytes, addr: int) -> str:
    """cp932 decode of the NUL-terminated string at absolute offset `addr`."""
    if addr < 0 or addr >= len(blob):
        return ""
    end = blob.find(b"\x00", addr)
    if end < 0:
        end = len(blob)
    raw = blob[addr:end]
    try:
        return raw.decode("cp932")
    except UnicodeDecodeError:
        return raw.decode("cp932", "replace")


def statements(blob: bytes) -> list[dict[str, Any]]:
    """Split one decompressed script into statements.

    Returns `[{"off", "line", "tokens", "aligned"}]` where `tokens` is a list of
    `("int", value) | ("str", offset) | ("call", fn, argc) | ("jump", addr) |
    ("op", opcode)`.  Statements whose token walk does not land exactly on the
    footer are still returned (`aligned=False`) so nothing is silently dropped;
    over all 217 scripts only 48 of ~36k statements are misaligned.
    """
    base = string_table_offset(blob)
    if base is None:
        return []
    words: dict[int, int] = {}
    for i in range(0, len(blob) - 3, 4):
        words[i] = struct.unpack_from("<I", blob, i)[0]
    footers = [
        i
        for i in range(0, len(blob) - 8, 4)
        if words.get(i) == 0x7F and words.get(i + 4) == base
    ]
    out: list[dict[str, Any]] = []
    start = HEADER_SIZE
    for foot in footers:
        if foot < start:
            continue
        toks: list[Any] = []
        i = start
        line = words.get(i, 0)
        i += 4
        while i < foot:
            w = words.get(i)
            if w is None:
                break
            if w == OP_PUSH_INT:
                toks.append(("int", words.get(i + 4)))
                i += 8
            elif w == OP_PUSH_STR:
                toks.append(("str", words.get(i + 4)))
                i += 8
            elif w == OP_CALL:
                toks.append(("call", words.get(i + 8), words.get(i + 4)))
                i += 12
            elif w == OP_JUMP:
                toks.append(("jump", words.get(i + 4)))
                i += 8
            else:
                toks.append(("op", w))
                i += 4
        out.append({
            "off": start,
            "line": line,
            "tokens": toks,
            "aligned": i == foot,
        })
        start = foot + 8
        if start >= len(blob):
            break
    return out


def _stack_args(tokens: list[Any]) -> list[tuple[int, list[tuple[str, Any]]]]:
    """Group a statement's tokens into `(function, args)` using stack order."""
    stack: list[tuple[str, Any]] = []
    calls: list[tuple[int, list[tuple[str, Any]]]] = []
    for tok in tokens:
        kind = tok[0]
        if kind in ("int", "str"):
            stack.append((kind, tok[1]))
        elif kind == "call":
            fn, argc = tok[1], tok[2]
            args = stack[-argc:] if argc and argc <= len(stack) else list(stack)
            calls.append((fn, args))
            if argc and argc <= len(stack):
                del stack[-argc:]
            else:
                stack.clear()
    return calls


def menu_options(blob: bytes) -> list[str]:
    """Select-menu option strings, in on-screen order (`push str` + `0x09`)."""
    opts: list[str] = []
    for st in statements(blob):
        toks = st["tokens"]
        for i, tok in enumerate(toks):
            if tok[0] == "str" and i + 1 < len(toks) and toks[i + 1] == ("op", OP_MENU_OPTION):
                opts.append(string_at(blob, tok[1]))
    return opts


def script_calls(blob: bytes) -> list[str]:
    """Script names this script transfers control to, in bytecode order.

    The transfer is opcode `0x0F0`, not a `0x3F` builtin call: the name is
    pushed first, then `0x0F0` runs that script.  `b230` for example ends with
    `push "b241" / 0x0F0` and `push "b242" / 0x0F0`.
    """
    out: list[str] = []
    for st in statements(blob):
        toks = st["tokens"]
        for i, tok in enumerate(toks):
            if tok == ("op", FN_JUMP):
                for j in range(i - 1, -1, -1):
                    if toks[j][0] == "str":
                        out.append(string_at(blob, toks[j][1]))
                        break
    return out


def parse_events(blob: bytes) -> Iterator[dict[str, Any]]:
    """Yield the story-relevant events of one script, in bytecode order.

    Event kinds:
      `speaker`  payload `name`   -- a speaker label for the following messages
      `message`  payload `text`, `speaker`
      `menu`     payload `options` (list[str])
      `bg`       payload `name`, `func`
      `sprite`   payload `name`
      `movie`    payload `path`
      `jump`     payload `name`
      `flag`     payload `name`, `value`
      `line`     payload `line` (statement line number, for diagnostics)
    """
    speaker = ""
    for st in statements(blob):
        toks = st["tokens"]
        strings = [t[1] for t in toks if t[0] == "str"]
        if len(toks) == 2 and toks[0][0] == "str" and toks[1] == ("op", OP_SPEAKER_LABEL):
            speaker = string_at(blob, toks[0][1])
            yield {"kind": "speaker", "line": st["line"], "name": speaker}
            continue
        calls = _stack_args(toks)
        for fn, args in calls:
            str_args = [string_at(blob, v) if k == "str" else int(v) for k, v in args]
            if fn == FN_MESSAGE:
                text = str_args[0] if str_args and isinstance(str_args[0], str) else ""
                yield {
                    "kind": "message",
                    "line": st["line"],
                    "text": text,
                    "speaker": speaker,
                }
            elif fn in CG_FUNCS:
                name = str_args[0] if str_args and isinstance(str_args[0], str) else ""
                yield {"kind": "bg", "line": st["line"], "name": name, "func": fn}
            elif fn in SPRITE_FUNCS:
                name = str_args[0] if str_args and isinstance(str_args[0], str) else ""
                yield {"kind": "sprite", "line": st["line"], "name": name}
            elif fn == FN_MOVIE:
                name = str_args[0] if str_args and isinstance(str_args[0], str) else ""
                yield {"kind": "movie", "line": st["line"], "path": name}
            elif fn == FN_SET_FLAG:
                yield {"kind": "flag", "line": st["line"], "args": str_args}
        for i, tok in enumerate(toks):
            if tok == ("op", FN_JUMP):
                for j in range(i - 1, -1, -1):
                    if toks[j][0] == "str":
                        yield {
                            "kind": "jump",
                            "line": st["line"],
                            "name": string_at(blob, toks[j][1]),
                        }
                        break
        opts = [
            string_at(blob, toks[i][1])
            for i in range(len(toks) - 1)
            if toks[i][0] == "str" and toks[i + 1] == ("op", OP_MENU_OPTION)
        ]
        if opts:
            yield {"kind": "menu", "line": st["line"], "options": opts}
