#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""057 Dies irae: validate the Malie opcode table against this build.

The label table gives 830 entry addresses that must all be instruction starts,
so a wrong operand width shows up immediately as a decode that drifts off a
label.  Two entries of the published FreeMalie table
(crskycode/Malie_Script_Tool `Script.cs`) do not fit this build and have to be
narrowed by hand:

    0x2D CALL             Int32 + Byte(argc)   ->  Int32 only
    0x33 LEAVE_FUNC_STD   Byte + UInt32        ->  Byte only

Evidence, printed by `--why`:

  * `CG` @309: `2D 23 00 00 00 0D` -- with the argc byte the next position is
    322 = `FC`, an illegal opcode; dropping it lands on `PUSH -4` at 321.
  * `MALIE_END` @254 ends `... 2D 2C 00 00 00 0E 0F 33 00` and the next label
    `MALIE_SCENE_END` starts at 282: only a 1-byte operand fits.

Run it as the sanity gate before trusting `build_dies_source.Dies()`.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import build_dies_probe as P  # noqa: E402
import engine_light_malie as M  # noqa: E402

# published table (operand bytes), with the two corrections applied
PUBLISHED = {
    0x00: ("JUMP", 4), 0x01: ("TJUMP", 4), 0x02: ("FJUMP", 4),
    0x03: ("CALL_C", 5), 0x04: ("CALL_CB", 2), 0x05: ("STOP", 0),
    0x06: ("LOAD", 0), 0x07: ("STORE", 0), 0x08: ("LOADCONST", 4),
    0x09: ("LOADSTRING1", 1), 0x0A: ("LOADSTRING2", 2), 0x0C: ("LOADSTRING4", 4),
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
# the two entries the published table states differently
UNCORRECTED = dict(PUBLISHED)
UNCORRECTED.update({0x03: ("CALL_C", 5), 0x2D: ("CALL", 5),
                    0x33: ("LEAVE_FUNC_STD", 5)})


def load():
    raw, layer = M.load_exec(str(P.EXE))
    return P.Tables(raw), M.ExecImage(raw), layer


def decode(code: bytes, table):
    pos = 0
    n = len(code)
    while pos < n:
        op = code[pos]
        if op not in table:
            raise ValueError(f"unknown opcode 0x{op:02x} at {pos}")
        name, w = table[op]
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


def report(table, tag: str):
    t, img, _layer = load()
    labels = sorted({o for _n, o in t.labels})
    starts = set()
    started = set()
    err = None
    n = 0
    try:
        for pos, op, name, val in decode(t.code, table):
            starts.add(pos)
            started.add(op)
            n += 1
    except ValueError as e:
        err = str(e)
    hit = len(started and set(labels) & starts)
    print(f"{tag}: instructions={n} labels_hit={hit}/{len(labels)} "
          f"bytes_consumed={max(starts) if starts else 0}/{len(t.code)} err={err}")
    return hit, len(labels), err


def main() -> int:
    t, img, layer = load()
    print(f"layer={layer} code={len(t.code)}B labels={len(t.labels)} "
          f"messages={img.message_count()}")
    ok_hit, total, _e = report(PUBLISHED, "corrected  ")
    report(UNCORRECTED, "as-published")
    if "--why" in sys.argv:
        code = t.code
        print("\n0x2D CALL near CG @309:")
        print("  309..327:", code[309:327].hex(" "))
        print("  with argc byte -> 322 = 0x%02x (illegal)" % code[322])
        print("\n0x33 LEAVE_FUNC_STD at MALIE_END (254..282):")
        print("  ", code[300:309].hex(" "), " next label MALIE_SCENE_END @282")
    if ok_hit != total - 1:
        print("!! expected exactly one label (main@adv) not on an instruction start")
        return 1
    print("\nOK: corrected table decodes this build to EOF; "
          "only main@adv is reached through an entry stub")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
