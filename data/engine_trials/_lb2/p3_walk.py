#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""LB2 probe 3: for each block, how does the walk terminate and what does the
raw string list look like?  Distinguishes

  walk_ok     : walk consumed the body and stopped on the 0x00 terminator
  walk_short  : walk stopped early (0x00 inside, or desync/exception)
  empty       : structurally valid but zero strings -> not a story scene
  garbage     : strings decode to mostly U+FFFD / control bytes
"""
from __future__ import annotations

import json
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))

from engine_reallive import (  # noqa: E402
    SECOND_XOR, ScenarioParser, _apply_xor2, _scenario_body, read_toc,
)

SEEN = Path(r"F:\Galgame\_extract\078-Little Busters\Little Busters! EX\SEEN.TXT")
KEYS = SECOND_XOR["LBEX"]


class Probe(ScenarioParser):
    def __init__(self, block: bytes) -> None:
        super().__init__(block)
        self.end = None
        self.stop_reason = ""

    def parse(self):
        self.cur.p = 0
        guard = 0
        try:
            while self.cur.p < len(self.cur.b) and guard < 2_000_000:
                guard += 1
                if not self._read():
                    self.stop_reason = "nul"
                    break
            else:
                self.stop_reason = "eof"
        except (EOFError, IndexError, struct.error, RecursionError) as exc:
            self.stop_reason = type(exc).__name__
            self.truncated = True
        self.end = self.cur.p
        return self.texts


def stats(raws: list[bytes]) -> dict:
    s = b"".join(raws).decode("cp932", "replace")
    n = max(len(s), 1)
    return {
        "chars": len(s),
        "hira": sum(1 for c in s if "\u3040" <= c <= "\u309f"),
        "kata": sum(1 for c in s if "\u30a0" <= c <= "\u30ff"),
        "han": sum(1 for c in s if "\u4e00" <= c <= "\u9fff"),
        "half": sum(1 for c in s if "\uff61" <= c <= "\uff9f"),
        "bad": s.count("\ufffd"),
        "ascii": sum(1 for c in s if " " <= c <= "~"),
        "ctrl": sum(1 for c in s if ord(c) < 0x20),
    }


def main() -> int:
    data = SEEN.read_bytes()
    want = {int(a) for a in sys.argv[1:]}
    rows = []
    for idx, (offs, ln) in enumerate(read_toc(data)):
        if offs <= 0 or ln <= 0 or offs + ln > len(data):
            continue
        body = _scenario_body(data[offs:offs + ln])[0]
        rec = {"idx": idx, "blen": len(body)}
        for tag, buf in (("plain", body), ("xor2", _apply_xor2(body, KEYS))):
            p = Probe(buf)
            raws = p.parse()
            st = stats(raws)
            rec[tag] = {
                "n": len(raws), "end": p.end, "stop": p.stop_reason,
                "full": p.end >= len(buf) - 1, **st,
                "sample": [r.decode("cp932", "replace") for r in raws[:8]],
            }
        rows.append(rec)

    (Path(__file__).resolve().parent / "p3_walk.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

    if want:
        for rec in rows:
            if rec["idx"] not in want:
                continue
            for tag in ("plain", "xor2"):
                d = rec[tag]
                print(f"\n--- scene {rec['idx']} blen={rec['blen']} [{tag}] "
                      f"n={d['n']} end={d['end']} stop={d['stop']} full={d['full']} "
                      f"chars={d['chars']} hira={d['hira']} han={d['han']} "
                      f"half={d['half']} bad={d['bad']} ctrl={d['ctrl']}")
                for s in d["sample"]:
                    print("    ", s[:90].replace("\n", "\\n"))
        return 0

    import collections
    # summary of the plain walk
    print(f"{'idx':>5} {'blen':>7} {'p.n':>5} {'p.end':>7} {'p.stop':>8} {'x.n':>5} {'x.bad':>6}")
    c = collections.Counter()
    for rec in rows:
        p, x = rec["plain"], rec["xor2"]
        c[(p["stop"], p["full"])] += 1
    print("plain stop/full:", dict(c))
    c2 = collections.Counter((r["xor2"]["stop"], r["xor2"]["full"]) for r in rows)
    print("xor2  stop/full:", dict(c2))
    print("\nblocks with zero strings in BOTH:",
          [r["idx"] for r in rows if r["plain"]["n"] == 0 and r["xor2"]["n"] == 0])
    print("\nblocks where plain walk reaches eof/full:",
          [r["idx"] for r in rows if r["plain"]["full"]])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
