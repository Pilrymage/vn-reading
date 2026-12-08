#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Try to lift the Chinese script out of the Enigma-packed 汉化 exe.

`nine_haruiro_CHS.exe` is 45,768,192 B while the retail exe is 4,410,880 B, and
its PE section table carries `.enigma1` with raw size 0x0272D000 (41,082,880 B)
plus `.enigma2` — an Enigma Protector / Virtual Box payload.  Enigma sometimes
stores the packed files *stored* (not compressed), so a GBK sweep is worth one
attempt.

A hit must look like prose: a run of >= 12 characters in which GBK 汉字 make up
more than 40 %, no control bytes, and no CJK-compatibility soup.
"""
from __future__ import annotations

import re
import struct
import sys
from collections import Counter
from pathlib import Path

GBK_LEAD = range(0x81, 0xFF)
GBK_TRAIL = [b for b in range(0x40, 0xFF) if b != 0x7F]


def pe_sections(path: Path) -> list[dict]:
    with open(path, "rb") as f:
        head = f.read(4096)
        e_lfanew = struct.unpack_from("<I", head, 0x3C)[0]
        nsec = struct.unpack_from("<H", head, e_lfanew + 6)[0]
        opt = struct.unpack_from("<H", head, e_lfanew + 20)[0]
        off = e_lfanew + 24 + opt
        out = []
        for i in range(nsec):
            o = off + 40 * i
            name = head[o : o + 8].rstrip(b"\x00").decode("latin-1")
            vsz, vad, rsz, roff = struct.unpack_from("<IIII", head, o + 8)
            out.append({"name": name, "vsz": vsz, "raw_size": rsz, "raw_off": roff})
        return out


def is_cjk(ch: str) -> bool:
    return "\u4e00" <= ch <= "\u9fff"


def gbk_runs(buf: bytes, min_len: int = 12) -> list[str]:
    """Walk GBK 2-byte pairs and keep long CJK-dense runs."""
    out: list[str] = []
    i = 0
    n = len(buf)
    cur: list[str] = []
    while i < n:
        b = buf[i]
        if 0x20 <= b <= 0x7E:  # printable ASCII
            cur.append(chr(b))
            i += 1
            continue
        if b in GBK_LEAD and i + 1 < n and buf[i + 1] in GBK_TRAIL:
            try:
                ch = buf[i : i + 2].decode("gbk")
            except UnicodeDecodeError:
                ch = ""
            if ch and is_cjk(ch):
                cur.append(ch)
                i += 2
                continue
        # run break
        if len(cur) >= min_len:
            out.append("".join(cur))
        cur = []
        i += 1
    if len(cur) >= min_len:
        out.append("".join(cur))
    return out


def main(argv: list[str]) -> int:
    exe = Path(argv[1])
    print(f"{exe.name}  {exe.stat().st_size} bytes", flush=True)
    secs = pe_sections(exe)
    for s in secs:
        print(f"  {s['name']:10} raw_off=0x{s['raw_off']:08x} raw_size=0x{s['raw_size']:08x}", flush=True)
    target = [s for s in secs if s["name"].startswith(".enigma1")]
    if not target:
        print("no .enigma1 section")
        return 1
    sec = target[0]
    with open(exe, "rb") as f:
        f.seek(sec["raw_off"])
        blob = f.read(sec["raw_size"])
    print(f"\nread {len(blob)} bytes from .enigma1", flush=True)
    hist = Counter(blob)
    ent = -sum((c / len(blob)) * __import__("math").log2(c / len(blob)) for c in hist.values())
    print(f"  byte entropy = {ent:.3f} bits/byte   (8.0 = compressed/encrypted)")
    print(f"  top bytes: {[(hex(k), v) for k, v in hist.most_common(5)]}", flush=True)

    runs = gbk_runs(blob)
    good = []
    for r in runs:
        cjk = sum(1 for c in r if is_cjk(c))
        if cjk / len(r) > 0.40 and cjk >= 8:
            good.append(r)
    print(f"  GBK runs >=12: {len(runs)}   prose-like: {len(good)}", flush=True)
    for r in good[:10]:
        print("    ", r[:60], flush=True)
    if good:
        # locate the first hit so the caller can hexdump it
        probe = good[0][:12].encode("gbk", "ignore")
        off = blob.find(probe)
        print(f"  first hit at section offset 0x{off:x} (file 0x{sec['raw_off'] + max(off,0):x})")
        if off >= 0:
            print("  hex:", blob[off : off + 48].hex())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
