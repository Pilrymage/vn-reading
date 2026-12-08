#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Coverage probe: Siglus Scene.pck — scene slots in the header vs scenes with text.

087 Angel Beats emits one `section` per scene that produced records, so the
question is why `scn_data_cnt` slots and the section count differ.
"""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))

import engine_siglus as S  # noqa: E402
import engine_siglus_code as C  # noqa: E402
import extract_siglus as X  # noqa: E402

PATHS = [
    r"D:\siglus_work\Scene.chs",
    r"F:\Galgame\_extract\087-Angel Beats! First Beat\Angel Beats! -1st beat- v1.03\Scene.chs",
]

path = next((p for p in PATHS if Path(p).exists()), None)
print("using", path)
pk = S.open_pack(path)
pk.element = X.ELEMENTS.get(pk.path.name) or S.solve_element(pk)
print("header:", repr(pk.header))
print("scn_data_cnt:", pk.header.scn_data_cnt, "index:", len(pk._index()))

st = Counter()
fail_examples = []
chars = 0
used = 0
for i in range(pk.header.scn_data_cnt):
    if not pk.blob(i):
        st["no_blob"] += 1
        continue
    try:
        d = pk.scene_bytes(i)
    except S.SiglusError as exc:
        st[f"scene_bytes_fail"] += 1
        continue
    if not S._header_ok(d):
        st["bad_header"] += 1
        fail_examples.append((i, len(d)))
        continue
    codec = S.detect_codec(d)
    h = S.parse_scene_header(d)
    strings = S.scene_strings(d, codec)
    code = d[h.scn_ofs:h.scn_ofs + h.scn_size]
    lab = X.labels_of(d, h)
    events = C.walk(code, entries=lab, labels=lab)
    recs = X.scene_records(pk, i, strings, events, lab)
    if recs:
        used += 1
        chars += sum(len(r["text"]) for r in recs if r.get("text"))
        st["with_text"] += 1
    else:
        st["header_ok_no_text"] += 1
        if len(fail_examples) < 30:
            fail_examples.append((i, len(d), len(strings)))
print("stats:", dict(st))
print("scenes_with_text:", used, "coverage:", round(used / max(pk.header.scn_data_cnt, 1), 3), "chars:", chars)
print("examples:", fail_examples[:20])
