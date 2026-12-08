#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Dump / survey the decrypted contents of 103-Newton's `scene.int`.

Usage:
    python extract_newton_scan.py [int_path]
"""
from __future__ import annotations

import collections
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_cs2_newton as E  # noqa: E402


def main() -> None:
    p = Path(sys.argv[1]) if len(sys.argv) > 1 else E.GAME / "scene.int"
    _raw, ents = E.read_kif(p)
    dec, filekey, seed = E.decrypt_table(p, ents)
    kinds = collections.Counter()
    encs = collections.Counter()
    chars_by_enc = collections.Counter()
    msgs_by_enc = collections.Counter()
    total = 0
    samples = collections.defaultdict(list)
    fh = p.open("rb")
    for e in dec[1:]:
        if not e["ok"]:
            kinds["<bad>"] += 1
            continue
        fh.seek(e["off"])
        blob = E.decrypt_data(fh.read(e["len"]), filekey)
        head = blob[:4]
        body = E.split_cst(blob)
        if body is None:
            kinds[head] += 1
            if len(samples[head]) < 2:
                samples[head].append(blob[:64].hex())
            continue
        lines = E.parse_cst(body)
        msg = b"".join(c for t, c in lines if t in (E.T_MSG, E.T_NAME))
        enc = E.pick_enc(msg)
        kinds["CatScene"] += 1
        encs[enc] += 1
        chars_by_enc[enc] += len(msg)
        msgs_by_enc[enc] += sum(1 for t, _ in lines if t == E.T_MSG)
        total += len(lines)
        if len(samples[enc]) < 3:
            recs = E.scene_text(body, enc)
            samples[enc].append([r["text"][:60] for r in recs[:4]])
    fh.close()
    print(f"{p.name}: {len(dec)-1} entries  filekey={filekey.hex()} seed={seed:#010x}")
    print("kind histogram:", {str(k): v for k, v in kinds.most_common(8)})
    print("CatScene enc votes:", dict(encs))
    print("msg chars by enc:", dict(chars_by_enc))
    print("messages by enc:", dict(msgs_by_enc))
    print("total string records:", total)
    for enc, ss in samples.items():
        print(f"\n--- {enc}")
        for s in ss:
            for line in s:
                print("   ", line)
    for k, v in samples.items():
        if isinstance(k, bytes):
            print(f"\n--- raw magic {k!r}: {v}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
