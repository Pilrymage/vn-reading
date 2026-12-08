#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Stage 6: inventory of escapes / markup / speaker names inside the Big5 text
runs, so the extractor can normalise instead of shipping engine residue."""
from __future__ import annotations

import re
import struct
import sys
from collections import Counter
from pathlib import Path

RIO = Path(r"F:\Galgame\_extract\106-Yume Miru Kusuri\梦见之药\rio.arc")
CJK = range(0x3400, 0xA000)


def rotr(b: bytes, n: int = 2) -> bytes:
    return bytes((((x >> n) | (x << (8 - n))) & 0xFF) for x in b)


def read_index(data: bytes):
    count = struct.unpack_from("<I", data, 8)[0]
    idx = struct.unpack_from("<I", data, 12)[0]
    out = []
    for i in range(count):
        b = idx + i * 17
        name = data[b:b + 9].split(b"\0")[0].decode("ascii", "replace")
        size, off = struct.unpack_from("<II", data, b + 9)
        out.append((name, size, off))
    return out


def content(run: bytes) -> str | None:
    try:
        s = run.decode("cp950")
    except UnicodeDecodeError:
        return None
    if not any(ord(ch) in CJK for ch in s):
        return None
    return s


def main() -> None:
    data = RIO.read_bytes()
    entries = read_index(data)
    esc = Counter()
    ascii_chars = Counter()
    names = Counter()
    lead = Counter()
    total_runs = 0
    total_chars = 0
    bad = 0
    for name, size, off in entries:
        blob = rotr(data[off:off + size], 2)
        runs = []
        pos = 0
        while pos < len(blob):
            j = pos
            while j < len(blob) and blob[j] != 0:
                j += 1
            runs.append((pos, blob[pos:j]))
            pos = j + 1
        for i, (p, run) in enumerate(runs):
            s = content(run)
            if s is None:
                continue
            total_runs += 1
            total_chars += len(s)
            lead[s[0]] += 1
            for ch in s:
                if ord(ch) < 0x80:
                    ascii_chars[ch] += 1
            for m in re.finditer(r"\\.|%[A-Za-z0-9]{1,8}?[^\u4e00-\u9fff]*", s):
                esc[m.group()[:12]] += 1
            # candidate speaker: previous run, short, pure CJK
            if i > 0:
                pprev, prev = runs[i - 1]
                ps = content(prev)
                if ps and 1 <= len(ps) <= 4 and all(ord(c) in CJK for c in ps):
                    pre6 = blob[max(0, pprev - 6):pprev]
                    if b"\x42" in pre6:
                        names[ps] += 1
    print(f"content runs={total_runs} chars={total_chars}")
    print(f"\nfirst-char histogram (top 30): {lead.most_common(30)}")
    print(f"\nASCII chars inside content runs: {ascii_chars.most_common(40)}")
    print(f"\nescapes: {esc.most_common(40)}")
    print(f"\nspeaker candidates (top 40): {names.most_common(40)}")
    print(f"distinct speaker names: {len(names)}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
