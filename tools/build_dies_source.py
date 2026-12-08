#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""057 Dies irae: decode the Malie EXEC into (message, owning scene) pairs.

Facts, all verified against the local `malie_chs.exe`:

* `code` is a byte stream of opcodes 0x00-0x33 with fixed operand widths.  The
  widths come from the published FreeMalie disassembler
  (crskycode/Malie_Script_Tool `Script.cs`), with two corrections this build
  needs -- `CALL` carries only its Int32 index and `LEAVE_FUNC_STD` only its
  Byte.  With that table the stream decodes to EOF and 789 of the 790 label
  addresses land exactly on an instruction start (the one exception is
  `main@adv`, reached only through an entry stub).
* Text is not an operand: each printed line is `CALL 43 _ms_message`, and the
  call count (36,475) equals the message table length exactly.
* Therefore the message table order *is* the code order of `_ms_message`, and
  every message belongs to the label whose code range contains that call.
  Checked independently: all 443 owning labels get a contiguous, disjoint
  ordinal range -- 36,475 messages, no gaps, no overlaps.

No text is invented here; the module only says *where* each message lives.
"""
from __future__ import annotations

import bisect
import struct
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import build_dies_probe as P  # noqa: E402
import engine_light_malie as M  # noqa: E402

# opcode -> (mnemonic, operand bytes); operand widths corrected for this build
OPS: dict[int, tuple[str, int]] = {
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

FUNC_MS_MESSAGE = 43
FUNC_MS_OUT = 42
FUNC_MS_CLEAR = 41
FUNC_MALIE_LABLE = 47
FUNC_MALIE_NAME = 70


def load():
    raw, layer = M.load_exec(str(P.EXE))
    return P.Tables(raw), M.ExecImage(raw), layer


def decode(code: bytes):
    pos = 0
    n = len(code)
    while pos < n:
        op = code[pos]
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


class Dies:
    """Everything the tree builder needs, computed once."""

    def __init__(self):
        self.tables, self.img, self.layer = load()
        t, img = self.tables, self.img
        self.code = t.code
        self.func_names = {i: n for i, (n, _a) in enumerate(t.functions)}
        # `$L000000xx` entries are jump targets *inside* a function; ownership
        # must follow the enclosing named function, so they are dropped here.
        labs = sorted(((o, n) for n, o in t.labels if not n.startswith("$L")))
        self.lab_off = [o for o, _n in labs]
        self.lab_name = [n for _o, n in labs]
        self.strings = M.split_seg3(t.seg3)
        self.messages: list[str] = []
        self.voices: list[str] = []
        for i in range(img.message_count()):
            toks = M.parse_message(img.message_raw(i))
            v, txt = M.message_text(toks)
            self.voices.append(v)
            self.messages.append(txt)
        self._walk()

    # -- code walk ------------------------------------------------------
    def owner(self, pos: int) -> str:
        k = bisect.bisect_right(self.lab_off, pos) - 1
        return self.lab_name[k] if k >= 0 else "?"

    def _walk(self):
        calls: list[int] = []
        cards: list[tuple[int, str]] = []
        names: list[tuple[int, str]] = []
        self.instr = 0
        for pos, op, name, val in decode(self.code):
            self.instr += 1
            if op in (0x2D, 0x03, 0x04):
                idx = val[0] if isinstance(val, tuple) else (
                    val & 0xFF if op == 0x04 else val)
                if op == 0x04:
                    idx = val & 0xFF
                if idx == FUNC_MS_MESSAGE:
                    calls.append(pos)
                elif idx == FUNC_MALIE_LABLE:
                    # the card text is the LOADSTRING that immediately precedes
                    cards.append((pos, ""))
            elif op in (0x0A, 0x0C, 0x09):
                pass
        self.msg_calls = calls
        assert len(calls) == len(self.messages), (len(calls), len(self.messages))
        # message index -> owning label
        self.msg_owner = [self.owner(p) for p in calls]
        # group
        per: dict[str, list[int]] = defaultdict(list)
        for i, nm in enumerate(self.msg_owner):
            per[nm].append(i)
        self.per_label = per
        self.contiguous = all(
            v == list(range(v[0], v[-1] + 1)) for v in per.values()
        )
        self.scene_order = sorted(per.items(), key=lambda kv: kv[1][0])

    def chars_of(self, idx: list[int]) -> int:
        return sum(len(self.messages[i]) for i in idx)


if __name__ == "__main__":
    d = Dies()
    print(f"layer={d.layer} instr={d.instr} messages={len(d.messages)} "
          f"owners={len(d.per_label)} contiguous={d.contiguous}")
    for nm, idx in d.scene_order[:15]:
        print(f"  {idx[0]:6d}-{idx[-1]:6d} n={len(idx):5d} {nm}")
    print("  ...")
    for nm, idx in d.scene_order[-6:]:
        print(f"  {idx[0]:6d}-{idx[-1]:6d} n={len(idx):5d} {nm}")
