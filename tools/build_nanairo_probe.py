#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Recover the per-file byte boundaries of `chs.pck` (090, Chinese patch).

`chs.pck` is the NanaPatch EVB container.  Its node table lists 656 nodes
(125 `*.MES`, 132 `FLAG*`, 132 `SaveData*`, 132 `sel*`, 132 `thm*`, xml/dat),
but every node carries the *original Japanese* `decompressed size`, not the
length of the Chinese payload, so cumulative offsets do not land on anything.

What is true: the patch rewrote only the `Msg` / string operands.  Every stretch
of pure bytecode is byte-identical between `Script.arc`'s decompressed scripts
and `chs.pck`.  So a 32-byte string-free slice from a JP script, located
uniquely inside `chs.pck`, gives that script's start by subtraction.

Output (`--json`): `{name: {"start": int, "jp_len": int, "votes": [...]}}`.
"""
from __future__ import annotations

import json
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import engine_liarsoft_gsi as G  # noqa: E402

GAME = Path(r"F:\Galgame\_extract\090-Nanairo Reincarnation\ないろリンカネーション")
CN = GAME / "chs.pck"
ARC = GAME / "Script.arc"


def jp_scripts():
    entries, blob = G.read_arc(str(ARC))
    for name, size, decsize, off in entries:
        yield name, G.lzss_decompress(blob[off:off + size], capacity=decsize)


def gaps(data: bytes):
    """[(start, end)] bytecode stretches that contain no operand strings."""
    labels, exlabels, start, toks = G.mes_tokens(data)
    out = []
    for i, (addr, op, kind, _v) in enumerate(toks):
        if kind == "":
            continue
        end = toks[i + 1][0] if i + 1 < len(toks) else len(data)
        nxt = toks[i + 1][0] if i + 1 < len(toks) else len(data)
        if kind in ("MSG", "STR", "PUSHSTR"):
            out.append((end, nxt))
    return out


def main() -> None:
    cn = CN.read_bytes()
    result = {}
    miss = []
    for name, data in jp_scripts():
        votes = []
        for a, b in gaps(data):
            if b - a < 40:
                continue
            s = a + 8
            pat = data[s:s + 32]
            if len(pat) < 32:
                continue
            pos = cn.find(pat)
            if pos < 0 or cn.find(pat, pos + 1) >= 0:
                continue
            votes.append(pos - s)
        tally = {}
        for v in votes:
            tally[v] = tally.get(v, 0) + 1
        best = sorted(tally.items(), key=lambda kv: -kv[1])[:3]
        result[name] = {"jp_len": len(data), "votes": best,
                        "n": len(votes)}
        if not best:
            miss.append(name)
    print(f"scripts {len(result)}, without an anchor: {len(miss)}")
    for name, r in list(result.items())[:8]:
        print(f"  {name:<24} jp_len={r['jp_len']:>7} anchors={r['n']:>2} top={r['votes']}")
    if miss:
        print("no anchor:", ", ".join(miss[:20]))
    if "--json" in sys.argv:
        out = Path(sys.argv[sys.argv.index("--json") + 1])
        out.write_text(json.dumps(result, ensure_ascii=False, indent=1),
                       encoding="utf-8")
        print("wrote", out)


if __name__ == "__main__":
    main()
