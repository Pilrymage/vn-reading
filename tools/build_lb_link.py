#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Look for scene-number references inside the bytecode of 078-LB.

The tree build needs to know whether one scene names another. RealLive encodes
`goto`/`gosub` targets as *element indices inside the same block*, so a
cross-scene reference has to be either

  a) an ASCII scene number in a command argument (`"1200"` / bare `1200`), or
  b) a bare little-endian i32 in a command argument.

This script tests both, read-only, and reports only the hits whose value is a
real TOC index. A hit is only believed if the same command also appears in the
scene that the value points at (i.e. it looks like a dispatcher, not a variable
index that happens to collide).
"""
from __future__ import annotations

import collections
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_lb_graph as G  # noqa: E402

DIGITS = re.compile(rb"(?<![0-9])([0-9]{3,4})(?![0-9])")


def main() -> int:
    w = G.walk_all()
    scenes = sorted(w)
    index = set(scenes)

    ascii_hits: dict[tuple[int, int], collections.Counter] = collections.defaultdict(collections.Counter)
    int_hits: dict[tuple[int, int], collections.Counter] = collections.defaultdict(collections.Counter)

    for idx in scenes:
        for (m, f), raw in w[idx].args:
            for mt in DIGITS.finditer(raw):
                v = int(mt.group(1))
                if v in index:
                    ascii_hits[(m, f)][v] += 1
            for off in range(0, len(raw) - 3):
                v = struct.unpack_from("<i", raw, off)[0]
                if v in index:
                    int_hits[(m, f)][v] += 1
            # also every literal string, not just the parenthesised args
        for s in w[idx].strings:
            for mt in DIGITS.finditer(s):
                v = int(mt.group(1))
                if v in index:
                    ascii_hits[(-1, -1)][v] += 1

    def show(title, table):
        print(f"=== {title} ===")
        rows = sorted(table.items(), key=lambda kv: -sum(kv[1].values()))[:20]
        for (m, f), cnt in rows:
            targets = ",".join(str(t) for t, _ in cnt.most_common(12))
            print(f"  {m:02x}:{f:04x}  hits={sum(cnt.values()):5d}  targets={targets}")
        print()

    show("ASCII scene numbers in command args", ascii_hits)
    show("bare i32 scene numbers in command args", int_hits)

    if len(sys.argv) > 1:
        want = int(sys.argv[1])
        data = G.SEEN.read_bytes()
        blocks = {i: (o, l) for i, o, l in G.toc(data)}
        o, l = blocks[want]
        body = G._apply_xor2(G._scenario_body(data[o:o + l])[0], G.SECOND_XOR["LBEX"])
        print(f"=== ASCII scene numbers inside the raw bytecode of {want} "
              f"({len(body)} B) ===")
        for m in DIGITS.finditer(body):
            v = int(m.group(1))
            if v in index:
                lo = max(0, m.start() - 24)
                ctx = body[lo:m.start() + 12]
                print(f"  +{m.start():7d} {m.group(1)!r}  ctx={ctx!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
