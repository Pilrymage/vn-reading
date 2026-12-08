#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe a Unity asset file: list TextAsset / MonoBehaviour script counts.

    python engine_unity_probe.py <file.assets|*.ab|bundle> [more...]
"""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

import UnityPy


def probe(path: Path) -> None:
    print(f"=== {path}  {path.stat().st_size/1e6:.1f} MB")
    try:
        env = UnityPy.load(str(path))
    except Exception as exc:  # noqa: BLE001
        print(f"  !! load failed: {type(exc).__name__}: {exc}")
        return
    counts: Counter[str] = Counter()
    ta = []
    for obj in env.objects:
        counts[obj.type.name] += 1
        if obj.type.name == "TextAsset":
            try:
                d = obj.read()
                name = getattr(d, "m_Name", "") or ""
                script = d.m_Script
                if isinstance(script, str):
                    script = script.encode("utf-8", "surrogateescape")
                ta.append((name, len(script)))
            except Exception as exc:  # noqa: BLE001
                ta.append((f"<err {exc}>", 0))
    print("  types:", dict(counts.most_common(12)))
    print(f"  TextAsset: {len(ta)}")
    for name, size in sorted(ta, key=lambda x: -x[1])[:25]:
        print(f"    {size:>9}  {name}")


if __name__ == "__main__":
    for p in sys.argv[1:]:
        probe(Path(p))
