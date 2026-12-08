#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Stage 5: aggregate record framing.

For every NUL-terminated run that decodes strictly as cp950 and contains at
least one CJK char ("content run"), record the raw bytes immediately before it
and whether it starts with the Big5 「 / ends with 」.  Grouping those byte
patterns reveals the record header without needing the full opcode table.
"""
from __future__ import annotations

import struct
import sys
from collections import Counter, defaultdict
from pathlib import Path

RIO = Path(r"F:\Galgame\_extract\106-Yume Miru Kusuri\梦见之药\rio.arc")
CJK = range(0x3400, 0xA000)
QUOTE_L, QUOTE_R = b"\xa1\x75", b"\xa1\x76"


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


def is_cjk_text(run: bytes) -> bool:
    if len(run) < 2:
        return False
    try:
        s = run.decode("cp950")
    except UnicodeDecodeError:
        return False
    if not any(ord(ch) in CJK for ch in s):
        return False
    # reject pure-ASCII identifiers that happen to be GBK/Big5-invalid anyway
    return True


def main() -> None:
    data = RIO.read_bytes()
    entries = read_index(data)
    prec = defaultdict(Counter)      # kind -> preceding-4-bytes counter
    samples = defaultdict(list)
    cnt = Counter()
    for name, size, off in entries:
        blob = rotr(data[off:off + size], 2)
        # walk runs
        pos = 0
        prev_runs = []
        while pos < len(blob):
            j = pos
            while j < len(blob) and blob[j] != 0:
                j += 1
            run = blob[pos:j]
            if is_cjk_text(run):
                head = run[:2]
                kind = "speech" if head == QUOTE_L else "other"
                if run.endswith(QUOTE_R):
                    kind = "speech" if kind == "speech" else "quote_end"
                pre = blob[max(0, pos - 8):pos]
                prec[kind][pre[-6:].hex(" ")] += 1
                cnt[kind] += 1
                if len(samples[kind]) < 12:
                    samples[kind].append((name, pos, pre.hex(" "), run[:40]))
            pos = j + 1

    print("counts:", dict(cnt))
    for kind in ("speech", "quote_end", "other"):
        print(f"\n=== {kind}: preceding 6 bytes, top 25 ===")
        for pat, n in prec[kind].most_common(25):
            print(f"  {n:<6} {pat}")
        print(f"--- samples ---")
        for name, pos, pre, run in samples[kind]:
            try:
                t = run.decode("cp950")
            except UnicodeDecodeError:
                t = run.decode("cp950", "replace")
            print(f"  [{name}+0x{pos:X}] pre={pre} {t!r}")

    # how many speech runs lack a preceding bracketed name?
    print("\n=== length histogram of content runs (bytes) ===")
    h = Counter()
    for name, size, off in entries:
        blob = rotr(data[off:off + size], 2)
        pos = 0
        while pos < len(blob):
            j = pos
            while j < len(blob) and blob[j] != 0:
                j += 1
            run = blob[pos:j]
            if is_cjk_text(run):
                h[min(len(run) // 20 * 20, 200)] += 1
            pos = j + 1
    print(sorted(h.items()))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
