#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Inspect how speaker cues are encoded inside a patched Nitro+ script."""
from __future__ import annotations

import re
import sys
from pathlib import Path

NAME = re.compile(rb"//\s*[\x5b\x51\x52]([^\x5d\x51\x52]{1,24})[\x5d\x51\x52]")


def main() -> int:
    roots = [Path(sys.argv[1])] if len(sys.argv) > 1 else []
    for root in roots:
        for f in sorted(root.glob("cn_*.nps")):
            raw = f.read_bytes()
            for m in NAME.finditer(raw):
                v = m.group(1)
                try:
                    jp = v.decode("cp932")
                except UnicodeDecodeError:
                    jp = "(fail)"
                try:
                    gb = v.decode("gbk")
                except UnicodeDecodeError:
                    gb = "(fail)"
                half = any("\uff61" <= c <= "\uff9f" for c in gb)
                if half or "?" in jp:
                    print(f"{f.name[:18]:<18} gbk={gb!r:<14} cp932={jp!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
