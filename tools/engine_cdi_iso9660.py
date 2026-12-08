#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""061: raw ISO9660 reader (no mount, no admin) + WARC header evidence table.

The release shipped two things: a pre-installed game tree `Future-h\\` and a
3.75 GB `AYA.ISO`.  Last round labelled this title "disc-image" because the ISO
is the biggest file, so step one is proving what the ISO actually is: we scan
for the "CD001" primary volume descriptor (sector 16, offset 0x8000 for a Mode1
image / 0x9318+ for raw 2352 images) and read the root directory record.

Step two prints, for every .WAR, the ShiinaRio header fields and checks
GARbro's `index_offset = 0xF182AD82 ^ u32@8` against the real file size.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

GAME = Path(r"F:\Galgame\_extract\061-Ayakashibito\Future-h")
ISO = GAME / "AYA.ISO"
OUT = Path(r"D:\github\vn-reading\tools\_iso_warc.txt")


def find_pvd(fh, size: int) -> int | None:
    """Locate the primary volume descriptor, trying Mode1 and raw-2352 layouts."""
    for base, stride, span in ((0x8000, 2048, 2048), (0x9318, 2352, 2048)):
        fh.seek(0)
        for i in range(64):
            fh.seek(base + i * stride)
            sec = fh.read(span)
            if len(sec) < 7 or sec[1:6] != b"CD001":
                continue
            if sec[0] == 1:                       # primary volume descriptor
                return base + i * stride
    return None


def iso_root(fh, pvd_off: int) -> list[tuple[str, int, int]]:
    fh.seek(pvd_off)
    pvd = fh.read(2048)
    root = pvd[156:190]
    lba, length = struct.unpack_from("<I", root, 2)[0], struct.unpack_from("<I", root, 10)[0]
    size = struct.unpack_from("<I", pvd, 80)[0]
    out = []
    data_off = pvd_off - 0x8000 + lba * 2048
    fh.seek(data_off)
    body = fh.read(length)
    i = 0
    while i < len(body):
        ln = body[i]
        if ln == 0:
            i = (i // 2048 + 1) * 2048
            continue
        rec = body[i:i + ln]
        ext = struct.unpack_from("<I", rec, 2)[0]
        dsize = struct.unpack_from("<I", rec, 10)[0]
        flags = rec[25]
        nlen = rec[32]
        name = rec[33:33 + nlen].decode("latin-1")
        if name not in ("\x00", "\x01"):
            out.append((name + ("/" if flags & 2 else ""), dsize, ext))
        i += ln
    return out, size


def main() -> None:
    lines: list[str] = []
    say = lines.append
    if ISO.exists():
        size = ISO.stat().st_size
        say(f"AYA.ISO  {size} bytes  ({size/2**30:.2f} GiB)")
        with open(ISO, "rb") as fh:
            pvd = find_pvd(fh, size)
            say(f"CD001 primary volume descriptor @ {pvd if pvd is None else hex(pvd)}")
            if pvd is not None:
                ents, vol = iso_root(fh, pvd)
                say(f"volume size {vol} bytes")
                for name, dsize, ext in ents[:40]:
                    say(f"   {dsize:>12}  lba={ext:<8} {name}")
    else:
        say("AYA.ISO missing")

    say("\n--- WARC header table ---")
    say(f"{'file':14s} {'size':>10} {'u32@8':>10} {'0xF182AD82^u32@8':>18} {'inside?':>8} {'tail':>9}")
    for p in sorted(GAME.glob("*.WAR")):
        raw_head = p.open("rb")
        head = raw_head.read(0x20)
        raw_head.close()
        n = p.stat().st_size
        if head[:4] != b"WARC":
            say(f"{p.name:14s} {n:>10}   (not WARC: {'mpeg' if head[:4]==b'\\x00\\x00\\x01\\xba' else head[:4]!r})")
            continue
        v = head[7] - 0x30
        u = struct.unpack_from("<I", head, 8)[0]
        idx = 0xF182AD82 ^ u
        say(f"{p.name:14s} {n:>10} {u:#010x} {idx:>18} {'yes' if idx < n else 'NO':>8} {n-idx:>9}")

    # hexdump of the tail region that must hold the encrypted index
    t0 = GAME / "AYAL_T0.WAR"
    raw = t0.read_bytes()
    idx = 0xF182AD82 ^ struct.unpack_from("<I", raw, 8)[0]
    say(f"\nAYAL_T0.WAR  index region @ {idx:#x} .. {len(raw):#x}  ({len(raw)-idx} bytes)")
    body = raw[idx:]
    for o in range(0, len(body), 32):
        seg = body[o:o + 32]
        say(f"  {idx+o:#06x}  " + " ".join(f"{b:02x}" for b in seg))

    OUT.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
