#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Smoke-test engine_reallive on Little Busters EX (raw SEEN.TXT)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine_reallive import read_seen, scene_texts  # noqa: E402

PATH = r"F:\Galgame\_extract\078-Little Busters\Little Busters! EX\SEEN.TXT"

scenes = read_seen(PATH)
print(f"scenes parsed: {len(scenes)}  first idx={scenes[0][0] if scenes else None}")

total_lines = 0
total_chars = 0
empty = 0
for idx, body in scenes:
    texts = scene_texts(body)
    if not texts:
        empty += 1
    total_lines += len(texts)
    total_chars += sum(len(t) for t in texts)

print(f"scenes with no text: {empty}")
print(f"lines={total_lines} chars={total_chars}")

for idx, body in scenes[:3]:
    texts = scene_texts(body)
    print(f"\n--- scene {idx}  lines={len(texts)}")
    for t in texts[:8]:
        print("   ", t[:60])
