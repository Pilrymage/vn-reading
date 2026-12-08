#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Measure how far a per-line CD_NAME sits from the CD_TEXT it belongs to.

The window dump showed every dialogue line compiles to
`PUSH FM_STR <name>; 0x32 NAME; ... 0x31 TEXT`, with the name-definition block at
the top of a scene emitting dozens of extra 0x32 that never reach a TEXT.  This
script counts, over every scene, the instruction distance from each TEXT back to
the nearest preceding NAME so the pairing window can be chosen from data.
"""
from __future__ import annotations

import collections
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_siglus as S  # noqa: E402
import engine_siglus_code as C  # noqa: E402

EL_CHS = bytes.fromhex("DDE02EF6DE30EF64078B19A84ED3BB14")


def main() -> None:
    pk = S.open_pack(r"D:\siglus_work\Scene.chs")
    pk.element = EL_CHS
    gaps = collections.Counter()
    named = unnamed = 0
    name_total = 0
    texts_multi = 0
    per_scene: list[tuple[str, int, int]] = []
    for i in range(pk.header.scn_data_cnt):
        if not pk.blob(i):
            continue
        try:
            d = pk.scene_bytes(i)
        except S.SiglusError:
            continue
        h = S.parse_scene_header(d)
        code = d[h.scn_ofs:h.scn_ofs + h.scn_size]
        strings = S.scene_strings(d, "xor")
        # linear instruction decode of the whole code section
        idx = 0
        pos = 0
        pending_name: int | None = None
        pending_idx = -1
        n_named = n_text = 0
        while pos < len(code):
            r = C._Reader(code, pos)
            op = r.u8()
            try:
                stack, kind, val = _decode_one(r, op)
            except C.CodeError:
                break
            pos = r.pos
            idx += 1
            if kind == "name":
                pending_name = val
                pending_idx = idx
                name_total += 1
            elif kind == "text":
                n_text += 1
                if pending_name is not None:
                    gaps[idx - pending_idx] += 1
                    n_named += 1
                    named += 1
                else:
                    unnamed += 1
        per_scene.append((pk.scene_names[i] if i < len(pk.scene_names) else str(i), n_named, n_text))
    print(f"TEXT total={named + unnamed} withNameWithinAnyEarlier={named} "
          f"({100 * named / max(1, named + unnamed):.1f}%)")
    print("gap histogram (instructions NAME->TEXT):", gaps.most_common(14))
    for name, nn, nt in per_scene[:6]:
        print(f"  {name:<28} named={nn} text={nt}")


def _decode_one(r: C._Reader, op: int):
    """Decode one instruction; return (stack_effect, kind, value)."""
    if op == C.CD_NONE:
        return 0, "", None
    if op == C.CD_NL:
        r.i32(); return 0, "", None
    if op == C.CD_PUSH:
        form = r.i32(); value = r.i32()
        return 1, "push_str" if form == C.FM_STR else "", value
    if op == C.CD_POP:
        r.i32(); return -1, "", None
    if op == C.CD_COPY:
        r.i32(); return 1, "", None
    if op == C.CD_PROPERTY:
        return 1, "", None
    if op == C.CD_COPY_ELM:
        return 0, "", None
    if op == C.CD_DEC_PROP:
        r.i32(); r.i32(); return 1, "", None
    if op == C.CD_ELM_POINT:
        return -1, "", None
    if op == C.CD_ARG:
        return 0, "", None
    if op in (C.CD_GOTO, C.CD_GOTO_TRUE, C.CD_GOTO_FALSE):
        r.i32(); return 0, "", None
    if op in (C.CD_GOSUB, C.CD_GOSUBSTR):
        r.i32(); r.argforms(); return 1, "", None
    if op == C.CD_RETURN:
        r.argforms(); return 0, "", None
    if op == C.CD_EOF:
        raise C.CodeError("eof")
    if op == C.CD_ASSIGN:
        r.i32(); r.i32(); r.i32(); return 0, "", None
    if op == C.CD_OPERATE_1:
        r.i32(); r.u8(); return 0, "", None
    if op == C.CD_OPERATE_2:
        r.i32(); r.i32(); r.u8(); return -1, "", None
    if op == C.CD_COMMAND:
        r.i32(); r.argforms()
        named = r.i32()
        if named < 0 or named > 4096:
            raise C.CodeError("named")
        for _ in range(named):
            r.i32()
        r.i32(); return 1, "", None
    if op == C.CD_TEXT:
        r.i32(); return -1, "text", None
    if op == C.CD_NAME:
        return -1, "name", None
    if op in (C.CD_SEL_BLOCK_START, C.CD_SEL_BLOCK_END):
        return 0, "", None
    raise C.CodeError(f"op {op:#x}")


if __name__ == "__main__":
    main()
