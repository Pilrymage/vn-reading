# -*- coding: utf-8 -*-
"""Ef: A Fairy Tale of the Two (085) -- minori PAZ key hunt for ef_fd.

Verified header of scr_sc.paz (1,133,532 B):
    raw  : cf cc f5 cc ce aa*27 | 32 ab aa aa
    XOR 0xAA  ->  "ef_fd" + 27 zero bytes | toc_len = 0x198 (408)
    simple_key = (raw_toc_len >> 24) & 0xFF = 0xAA   <- same rule as eden*/Trinoline
    TOC at 0x24, 408 bytes, Blowfish-ECB with an unknown 32-byte index key.

This script sweeps every candidate key we have (the 12-title exef2paz table from
tools/engine_paz_tables.py plus synthetic candidates) against the TOC and scores
the plaintext by entry_count + filename shape.
"""
from __future__ import annotations

import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from engine_paz import Blowfish            # noqa: E402
from engine_paz_tables import KEYS_BLOB   # noqa: E402

BASE = r"F:\Galgame\_extract\085-Ef A Fairy Tale of the Two\天使的日曜日(精简版)（高质量）"


def load_toc():
    raw = open(os.path.join(BASE, "scr_sc.paz"), "rb").read(0x400)
    simple = (struct.unpack_from("<I", raw, 0x20)[0] >> 24) & 0xFF
    x = bytes(c ^ simple for c in raw)
    toc_len = struct.unpack_from("<I", x, 0x20)[0]
    toc = x[0x24:0x24 + toc_len]
    return raw, x, simple, toc_len, toc


def score(pt: bytes):
    if len(pt) < 8:
        return None
    n = struct.unpack_from("<I", pt, 0)[0]
    if not (1 <= n <= 0x8000):
        return None
    name = pt[4:80]
    m = re.match(rb"[a-z0-9_\-\.]{2,60}\x00", name)
    if not m:
        return None
    return n, m.group()[:-1].decode("latin-1")


def keys_from_table():
    out = []
    title = None
    for line in KEYS_BLOB.splitlines():
        if line.startswith("title: "):
            title = line[7:]
        elif line.startswith("arc: "):
            parts = line[5:].split("|")
            if len(parts) < 4:
                continue
            prefix = parts[0]
            for tag, hx in (("toc", parts[2]), ("dat", parts[3])):
                if len(hx) != 64:
                    continue
                out.append((f"{title}|{prefix}|{tag}", bytes.fromhex(hx)))
    return out


def synthetic():
    out = []
    for s in ("ef_fd", "ef_fd_cn", "ef_fd_sc", "ef-fd", "ef_fd.exe",
              "天使の日曜日", "tennshi no nichiyoubi", "ef_fd 2010", "minori"):
        b = s.encode("utf-8")[:32]
        out.append((f"pad16:{s}", b.ljust(32, b"\x00")))
        out.append((f"rep:{s}", (b * (32 // max(len(b), 1) + 1))[:32]))
    out.append(("zeros32", b"\x00" * 32))
    out.append(("ff32", b"\xFF" * 32))
    raw = open(os.path.join(BASE, "scr_sc.paz"), "rb").read(0x40)
    x = bytes(c ^ 0xAA for c in raw)
    out.append(("tag32", x[:32]))
    out.append(("tag_xor", raw[:32]))
    return out


def main():
    raw, hdr, simple, toc_len, toc = load_toc()
    print(f"simple_key=0x{simple:02x} toc_len=0x{toc_len:x} toc_bytes={len(toc)}")
    print("plaintext tag:", hdr[:32].rstrip(b"\x00"))

    cands = keys_from_table() + synthetic()
    print("candidates:", len(cands))

    variants = {
        "le": lambda k: k,
        "rev": lambda k: k[::-1],
        "u32rev": lambda k: b"".join(k[i:i + 4][::-1] for i in range(0, 32, 4)),
        "u32swap": lambda k: b"".join(k[i:i + 4] for i in range(0, 32, 4)),
    }
    hits = 0
    for label, key in cands:
        for vn, fn in variants.items():
            k2 = fn(key)
            try:
                bf = Blowfish(k2)
            except Exception:
                continue
            # two block orders: as-is and half-swapped
            for swapped in (False, True):
                pt = bf.decrypt(toc)
                if swapped:
                    pt = b"".join(pt[i + 4:i + 8] + pt[i:i + 4] for i in range(0, len(pt) - 7, 8)) + pt[len(pt) - (len(pt) % 8):]
                s = score(pt)
                if s:
                    hits += 1
                    print(f"  HIT {label} {vn} swap={swapped} entry_count={s[0]} first={s[1]}")
    print("hits:", hits)


if __name__ == "__main__":
    main()
