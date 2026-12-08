#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""047-Moon.: probe the `MOON..cdi` image layer by layer.

The record (`047-Moon..json`, engine `avg32`) was produced by content-scanning
the disc image; the note says the ISO directory records were "encrypted".  They
are not: the image is a raw 2352-byte-sector DiscJuggler dump whose first 150
sectors are the CDI driver area, so `ISO_base = 2352 * 150 = 352800`, sector
data at `+16`, and a standard ISO9660 PVD sits at sector 16.  This probe prints
what the disc actually contains:

    python build_moon_probe.py --tree      # directory listing
    python build_moon_probe.py --scan PAT  # grep a byte pattern in file data
    python build_moon_probe.py --dump FILE # hexdump one ISO file
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

IMG = Path(r"F:\Galgame\_extract\047-Moon\MOON..cdi")
BASE = 352800          # 2352 * 150: the CDI header / driver area
SECTOR = 2352
DATA = 16              # sync(12) + header(4)


class Iso:
    def __init__(self, path: Path = IMG) -> None:
        self.f = path.open("rb")
        self.size = path.stat().st_size
        self.f.seek(BASE + 16 * SECTOR + DATA)
        pvd = self.f.read(2048)
        if pvd[1:6] != b"CD001":
            raise SystemExit("no ISO9660 PVD at sector 16")
        self.vol_size = struct.unpack_from("<I", pvd, 80)[0]
        self.vol_id = pvd[40:72].decode("cp932", "replace").strip()

    def read(self, lba: int, size: int) -> bytes:
        out = bytearray()
        while size > 0:
            self.f.seek(BASE + lba * SECTOR + DATA)
            chunk = self.f.read(min(2048, size))
            if not chunk:
                break
            out += chunk
            size -= len(chunk)
            lba += 1
        return bytes(out)

    def dirs(self, lba: int, size: int) -> list[dict]:
        body = self.read(lba, size)
        out, i = [], 0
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
            raw = rec[33:33 + nlen]
            i += ln
            if nlen == 1 and raw in (b"\x00", b"\x01"):
                continue
            name = raw.decode("cp932", "replace")
            out.append({"name": name, "lba": ext, "size": dsize, "dir": bool(flags & 2)})
        return out

    def walk(self, lba: int = 20, size: int = 2048, prefix: str = "", depth: int = 0):
        for e in self.dirs(lba, size):
            path = f"{prefix}/{e['name']}"
            print(f"{'  ' * depth}{e['size']:>10}  lba={e['lba']:<7} {path}")
            if e["dir"] and depth < 3:
                self.walk(e["lba"], e["size"], path, depth + 1)

    def find(self, name: str, lba: int = 20, size: int = 2048) -> list[dict]:
        hits = []
        for e in self.dirs(lba, size):
            if e["name"].upper() == name.upper():
                hits.append(e)
            if e["dir"]:
                hits += self.find(name, e["lba"], e["size"])
        return hits


def main() -> None:
    iso = Iso()
    print(f"volume '{iso.vol_id}'  {iso.vol_size} sectors  file {iso.size:,} B")
    if "--tree" in sys.argv or len(sys.argv) == 1:
        iso.walk()
    if "--scan" in sys.argv:
        pat = sys.argv[sys.argv.index("--scan") + 1].encode("cp932")
        cur = 0
        step = 1024 * 1024
        n = 0
        while cur < iso.size:
            iso.f.seek(cur)
            blob = iso.f.read(step)
            at = blob.find(pat)
            while at >= 0:
                print(f"  {cur + at:#010x}")
                n += 1
                at = blob.find(pat, at + 1)
            cur += step
        print(f"  {n} hits")
    if "--ops" in sys.argv:
        name = sys.argv[sys.argv.index("--ops") + 1]
        hits = iso.find(name)
        blob = iso.read(hits[0]["lba"], hits[0]["size"])
        print(f"  {name}: {len(blob)} B")
        import re
        for m in re.finditer(
            rb"[\x21-\x7e\x81-\x9f\xe0-\xef][\x20-\x7e\x81-\x9f\xe0-\xef]{3,}", blob
        ):
            seg, pre = m.group(), blob[max(0, m.start() - 6):m.start()]
            print(f"{m.start():#06x} pre={pre.hex()} {seg[:70].decode('cp932', 'replace')}")
    if "--dump" in sys.argv:
        name = sys.argv[sys.argv.index("--dump") + 1]
        hits = iso.find(name)
        print(f"  {name}: {hits}")
        if hits:
            e = hits[0]
            blob = iso.read(e["lba"], min(e["size"], 4096))
            for o in range(0, len(blob), 32):
                print(f"  {o:06x}  " + " ".join(f"{b:02x}" for b in blob[o:o + 32]))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
