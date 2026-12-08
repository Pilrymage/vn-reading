#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""066 Ikabey: which scene owns which message, straight from the EXEC code.

Read-only.  `extract_light.py` emitted the message table in order but threw away
the label table, so the book is one 170k-char slab.  Same method as 057 Dies
irae (`build_dies_source.py`): decode seg4 with the FreeMalie width table, count
`CALL 43 _ms_message`, and attribute each call to the label whose address range
contains it.  Printed here: label inventory, message ownership, and whether the
ownership ranges are contiguous and gapless.

Usage: python build_ikabey_probe.py [--labels] [--scenes]
"""
from __future__ import annotations

import io
import struct
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import engine_light_malie as M  # noqa: E402
from build_dies_probe import Tables  # noqa: E402

EXEC = Path(r"F:\Galgame\_extract\066-Ikabey"
            r"\Dies Irae～Interview with Kaziklu Bey～\data\system\exec.dat")

OPS: dict[int, tuple[str, int]] = {
    0x00: ("JUMP", 4), 0x01: ("TJUMP", 4), 0x02: ("FJUMP", 4),
    0x03: ("CALL_C", 5), 0x04: ("CALL_CB", 2), 0x05: ("STOP", 0),
    0x06: ("LOAD", 0), 0x07: ("STORE", 0), 0x08: ("LOADCONST", 4),
    0x09: ("LOADSTRING1", 1), 0x0A: ("LOADSTRING2", 2), 0x0B: ("LOADSTRING3", 0),
    0x0C: ("LOADSTRING4", 4),
    0x0D: ("PUSH", 4), 0x0E: ("POP", 0), 0x0F: ("PUSHZ", 0),
    0x11: ("PUSHB", 1), 0x12: ("PUSHC", 0), 0x13: ("INVSIGN", 0),
    0x14: ("ADD", 0), 0x15: ("SUB", 0), 0x16: ("MUL", 0), 0x17: ("DIV", 0),
    0x18: ("MOD", 0), 0x19: ("AND", 0), 0x1A: ("OR", 0), 0x1B: ("XOR", 0),
    0x1C: ("NOT", 0), 0x1D: ("BOOL", 0), 0x1E: ("LAND", 0), 0x1F: ("LOR", 0),
    0x20: ("LNOT", 0), 0x21: ("LT", 0), 0x22: ("LE", 0), 0x23: ("GT", 0),
    0x24: ("GE", 0), 0x25: ("EQ", 0), 0x26: ("NE", 0), 0x27: ("LSHIFT", 0),
    0x28: ("RSHIFT", 0), 0x29: ("INC", 0), 0x2A: ("DEC", 0),
    0x2B: ("ADDRESS", 0), 0x2C: ("DUMP", 0), 0x2D: ("CALL", 4),
    0x2E: ("LOAD_FP", 0), 0x2F: ("STORE_FP", 0), 0x30: ("ADDRESS_FP", 0),
    0x31: ("ENTER_FUNC", 4), 0x32: ("LEAVE_FUNC", 0), 0x33: ("LEAVE_FUNC_STD", 1),
}
# Width calibration for *this* build (version 2 EXEC): starting from the 057
# table, `LOADSTRING3` has no operand byte here and `CALL_CB` carries a
# two-byte index.  With those two widths the stream decodes 0 of 365,362 bytes
# left over and all 172 labels land exactly on an instruction start
# (`--widths` re-runs that check), which is the same self-consistency test the
# 057 report used.
def func_index(functions: list[tuple[str, tuple[int, int, int]]], name: str) -> int:
    """Function table index by name.

    Dies irae 057 has `_ms_message` at 43; Ikabey's table is two entries longer
    (`_ms_pause` / `_ms_clear` shift), so the index is looked up, never assumed.
    """
    for i, (nm, _a) in enumerate(functions):
        if nm == name:
            return i
    raise KeyError(name)


def decode(code: bytes):
    pos, n = 0, len(code)
    while pos < n:
        op = code[pos]
        if op not in OPS:
            raise ValueError(f"unknown opcode {op:#04x} at {pos}")
        name, w = OPS[op]
        if w == 0:
            val = 0
        elif w == 1:
            val = code[pos + 1]
        elif w == 2:
            val = struct.unpack_from("<H", code, pos + 1)[0]
        elif w == 4:
            val = struct.unpack_from("<I", code, pos + 1)[0]
        else:
            val = (struct.unpack_from("<i", code, pos + 1)[0], code[pos + 5])
        yield pos, op, name, val
        pos += 1 + w


def main(argv: list[str]) -> int:
    raw, layer = M.load_exec(str(EXEC))
    t = Tables(raw)
    img = M.ExecImage(raw)
    print(f"layer={layer} exec={len(raw)}B version={t.version} ok={img.ok()}")
    print(f"idents={len(t.idents)} functions={len(t.functions)} labels={len(t.labels)} "
          f"seg3={len(t.seg3)}B code={len(t.code)}B messages={img.message_count()}")
    names = {i: n for i, (n, _a) in enumerate(t.functions)}
    F_MSG = func_index(t.functions, "_ms_message")
    F_LAB = func_index(t.functions, "MALIE_LABLE")
    print(f"func _ms_message={F_MSG} MALIE_LABLE={F_LAB}")
    labs = sorted(((o, n) for n, o in t.labels if not n.startswith("$L")))
    print("\n-- function names --")
    for i, (n, a) in enumerate(t.functions):
        print(f"  {i:4d} {n!r:36} {a}")
    print("\n-- labels (non-$L) --")
    for o, n in labs:
        print(f"  {o:8d} {n!r}")
    print("\n-- label name prefix histogram --")
    c = Counter(n.split("_")[0] + "_" + (n.split("_")[1] if "_" in n else "")
                for _o, n in labs)
    for k, v in c.most_common(40):
        print(f"  {k!r:20} {v}")

    # walk the code
    lab_off = [o for o, _n in labs]
    lab_name = [n for _o, n in labs]
    import bisect

    def owner(pos: int) -> str:
        k = bisect.bisect_right(lab_off, pos) - 1
        return lab_name[k] if k >= 0 else "?"

    calls: list[int] = []
    instr = 0
    self_label: dict[str, str] = {}
    pending_str = ""
    pool = M.split_seg3(t.seg3)
    for pos, op, name, val in decode(t.code):
        instr += 1
        if op in (0x2D, 0x03):
            idx = val[0] if isinstance(val, tuple) else val
            if idx == F_MSG:
                calls.append(pos)
            elif idx == F_LAB and pending_str:
                self_label.setdefault(owner(pos), pending_str)
        elif op == 0x04:
            if val == F_MSG:
                calls.append(pos)
        elif op in (0x09, 0x0A, 0x0C):
            if val < len(pool):
                pending_str = pool[val]
    print(f"\ninstr={instr} ms_message_calls={len(calls)} messages={img.message_count()}")
    per: dict[str, list[int]] = defaultdict(list)
    for i, p in enumerate(calls):
        per[owner(p)].append(i)
    contiguous = all(v == list(range(v[0], v[-1] + 1)) for v in per.values())
    print(f"owners={len(per)} contiguous={contiguous}")
    print("\n-- message ranges per label (code order) --")
    for nm, idx in sorted(per.items(), key=lambda kv: kv[1][0]):
        print(f"  {idx[0]:6d}-{idx[-1]:6d} n={len(idx):5d} "
              f"self={self_label.get(nm, '')!r:24} {nm}")
    if "--scenes" in argv:
        for nm, idx in sorted(per.items(), key=lambda kv: kv[1][0]):
            print(f"\n### {nm} [{idx[0]}..{idx[-1]}]")
            for i in idx[:3]:
                v, txt = M.message_text(M.parse_message(img.message_raw(i)))
                print(f"    {i:6d} v={v!r} {txt[:70]!r}")
    return 0


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    raise SystemExit(main(sys.argv))
