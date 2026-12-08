#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Where do speaker names live inside a KiriKiriZ PSB string pool?

Dumps the byte layout around a known dialogue string so the length prefixes and
the neighbour strings become visible, for both 9-nine (CP932) and ATRI (UTF-8).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

TOOLS = Path(r"D:\github\vn-reading\tools")
sys.path.insert(0, str(TOOLS))

import extract_kkz_scn as E  # noqa: E402

CACHE = Path(os.environ.get("TEMP", ".")) / "kkz_cache"


def load(tag: str, name: str) -> bytes:
    data = (CACHE / tag / name).read_bytes()
    nl = data.index(b"\n")
    adler = int(data[:nl].decode().split()[0], 16)
    got = E.recover(data[nl + 1 :], adler)
    assert got, name
    return got[0]


def show(plain: bytes, needle: str, enc: str, span: int = 3) -> None:
    raw = plain.decode(enc, "replace")
    i = raw.find(needle)
    if i < 0:
        print(f"   needle not found: {needle[:30]!r}")
        return
    print(f"   found at char {i}  (bytes {i * len(enc and needle[:1])}?)")
    lo = max(0, i - 260)
    hi = min(len(raw), i + len(needle) + 260)
    print("   before:", repr(raw[lo:i]))
    print("   needle:", repr(raw[i : i + len(needle)]))
    print("   after :", repr(raw[i + len(needle) : hi]))


def main() -> None:
    print("## nine scn/c01a.txt.scn (cp932)")
    p = load("nine", "scn__c01a.txt.scn.raw")
    for needle in ("ならば", "敵だな", "キミたちは"):
        show(p, needle, "cp932")

    print("\n## atri b101.ks.scn (utf-8)")
    a = load("atri", "b101.ks.scn.raw")
    for needle in ("什么？听不清啊", "哎！？"):
        show(a, needle, "utf-8")


if __name__ == "__main__":
    main()
