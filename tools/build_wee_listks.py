#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""List every `.ks` entry name in an XP3 (index only, no payload reads)."""
from __future__ import annotations

import sys
from pathlib import Path

import krkrxp3


def main() -> int:
    for arg in sys.argv[1:]:
        p = Path(arg)
        try:
            arc = krkrxp3.XP3(p, silent=True)
            names = [f.file_path for f in arc]
        except Exception as e:  # noqa: BLE001
            print(f"!! {p}: {e}")
            continue
        ks = sorted(n for n in names if n.lower().endswith(".ks"))
        print(f"=== {p.name}: {len(names)} entries, {len(ks)} .ks")
        for n in ks:
            print("   ", n)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
