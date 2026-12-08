#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""LB2 probe 4: trace one block's opcode walk (position + opcode + result)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))

from engine_reallive import (  # noqa: E402
    SECOND_XOR, ScenarioParser, _apply_xor2, _scenario_body, read_toc,
)

SEEN = Path(r"F:\Galgame\_extract\078-Little Busters\Little Busters! EX\SEEN.TXT")
KEYS = SECOND_XOR["LBEX"]


class Tracer(ScenarioParser):
    def __init__(self, block: bytes, verbose: bool = True) -> None:
        super().__init__(block)
        self.v = verbose

    def _read(self) -> bool:
        p0 = self.cur.p
        c = self.cur.peek()
        r = super()._read()
        if self.v:
            n_new = len(self.texts)
            print(f"  {p0:5d}: {c:02x} -> {self.cur.p:5d}  texts={n_new}"
                  + ("  STOP" if not r else ""))
        return r


def main() -> int:
    idx = int(sys.argv[1])
    which = sys.argv[2] if len(sys.argv) > 2 else "xor2"
    limit = int(sys.argv[3]) if len(sys.argv) > 3 else 400
    data = SEEN.read_bytes()
    for i, (offs, ln) in enumerate(read_toc(data)):
        if i != idx:
            continue
        body = _scenario_body(data[offs:offs + ln])[0]
        if which == "xor2":
            body = _apply_xor2(body, KEYS)
        print(f"scene {idx} len={len(body)} mode={which}")
        t = Tracer(body, verbose=being_verbose())
        raws = t.parse()
        print(f"  strings={len(raws)} end={t.cur.p}")
        for r in raws[:20]:
            print("   ", r[:80])
        return 0
    return 1


def being_verbose() -> bool:
    return "--quiet" not in sys.argv


if __name__ == "__main__":
    raise SystemExit(main())
