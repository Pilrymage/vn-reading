#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Diagnose how CD_NAME (0x32) and CD_TEXT (0x31) are actually paired.

Prints the raw instruction window before every TEXT of one scene, so the pairing
rule is read off the bytecode instead of guessed.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_siglus as S  # noqa: E402
import engine_siglus_code as C  # noqa: E402

EL_CHS = bytes.fromhex("DDE02EF6DE30EF64078B19A84ED3BB14")


def instrs(code: bytes, maxn: int = 200000) -> dict[int, tuple[int, int, list]]:
    """Linear decode of one segment: offset -> (opcode, next_pc, i32 operands)."""
    out: dict[int, tuple[int, int, list]] = {}
    pos = 0
    while pos < len(code) and len(out) < maxn:
        here = pos
        r = C._Reader(code, pos)
        try:
            op = r.u8()
            operands: list = []
            if op == C.CD_NONE:
                pass
            elif op == C.CD_NL:
                operands = [r.i32()]
            elif op == C.CD_PUSH:
                operands = [r.i32(), r.i32()]
            elif op in (C.CD_POP, C.CD_COPY):
                operands = [r.i32()]
            elif op == C.CD_PROPERTY:
                pass
            elif op == C.CD_COPY_ELM:
                pass
            elif op == C.CD_DEC_PROP:
                operands = [r.i32(), r.i32()]
            elif op == C.CD_ELM_POINT:
                pass
            elif op == C.CD_ARG:
                pass
            elif op in (C.CD_GOTO, C.CD_GOTO_TRUE, C.CD_GOTO_FALSE):
                operands = [r.i32()]
            elif op in (C.CD_GOSUB, C.CD_GOSUBSTR):
                operands = [r.i32(), len(r.argforms())]
            elif op == C.CD_RETURN:
                operands = [len(r.argforms())]
            elif op == C.CD_EOF:
                pass
            elif op == C.CD_ASSIGN:
                operands = [r.i32(), r.i32(), r.i32()]
            elif op == C.CD_OPERATE_1:
                operands = [r.i32(), r.u8()]
            elif op == C.CD_OPERATE_2:
                operands = [r.i32(), r.i32(), r.u8()]
            elif op == C.CD_COMMAND:
                a = r.i32()
                forms = r.argforms()
                named = r.i32()
                ids = [r.i32() for _ in range(max(0, min(named, 64)))]
                ret = r.i32()
                operands = [a, len(forms), named, ids, ret]
            elif op == C.CD_TEXT:
                operands = [r.i32()]
            elif op in (C.CD_NAME, C.CD_SEL_BLOCK_START, C.CD_SEL_BLOCK_END):
                pass
            else:
                break
        except C.CodeError:
            break
        out[here] = (op, r.pos, operands)
        pos = r.pos
    return out


def main() -> None:
    idx = int(sys.argv[1]) if len(sys.argv) > 1 else 40
    pk = S.open_pack(r"D:\siglus_work\Scene.chs")
    pk.element = EL_CHS
    d = pk.scene_bytes(idx)
    h = S.parse_scene_header(d)
    ss = S.scene_strings(d, "xor")
    code = d[h.scn_ofs:h.scn_ofs + h.scn_size]
    ins = instrs(code)
    order = sorted(ins)
    print(f"scene {idx} {pk.scene_names[idx]} code={len(code)} decoded={len(ins)}")

    # linear window before each TEXT
    shown = 0
    for i, off in enumerate(order):
        op, _, operands = ins[off]
        if op != C.CD_TEXT:
            continue
        print(f"\n-- TEXT @{off:#x} str={operands[0]} {ss[operands[0]][:40]!r}")
        for j in range(max(0, i - 8), i + 1):
            o = order[j]
            oop, _, oo = ins[o]
            name = ""
            if oop == C.CD_PUSH and oo[0] == C.FM_STR and 0 <= oo[1] < len(ss):
                name = f"  -> {ss[oo[1]][:40]!r}"
            print(f"    {o:#08x} op=0x{oop:02X} {oo}{name}")
        shown += 1
        if shown >= 3:
            break

    # global statistics: gap (in instructions) from NAME to next TEXT
    gaps: list[int] = []
    pending: int | None = None
    for i, off in enumerate(order):
        op, _, _ = ins[off]
        if op == C.CD_NAME:
            pending = i
        elif op == C.CD_TEXT:
            if pending is not None:
                gaps.append(i - pending)
            pending = None
    print(f"\nNAME->next TEXT gaps (instructions): n={len(gaps)} "
          f"min={min(gaps) if gaps else '-'} median={sorted(gaps)[len(gaps)//2] if gaps else '-'} "
          f"max={max(gaps) if gaps else '-'}")
    import collections
    print("gap histogram:", collections.Counter(gaps).most_common(8))
    n_name = sum(1 for o in order if ins[o][0] == C.CD_NAME)
    n_text = sum(1 for o in order if ins[o][0] == C.CD_TEXT)
    print(f"NAME={n_name} TEXT={n_text} in this scene")


if __name__ == "__main__":
    main()
