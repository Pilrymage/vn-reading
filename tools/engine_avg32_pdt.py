#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""AVG32 `PDT10` / `PDT11` bitmap decoder + font-atlas recon for Kanon.

`tools/engine_avg32.py` covers the `PACL`/`PACK` archive only.  The image
format is taken verbatim from `siglus_rs/crates/avg32/src/pdt.rs` (fetched via
the local proxy, kept as `out/083_kanon/pdt.rs`):

    header 0x20: "PDT10"/"PDT11", u32 @8 = file size, u32 @0x0c = width,
                 u32 @0x10 = height, u32 @0x1c = mask offset (0 = no mask)
    PDT10 colours: from 0x20 (to mask): BGR888 pixels, flags byte MSB first,
                 bit=1 literal B,G,R; bit=0 -> u16 token,
                 count = (token & 0x0f) + 1, distance = (token >> 4) + 1 pixels
    PDT11 colours: palette 256 x u32 @0x20 ("BGR0"), index table 16 x u32
                 @0x420, indices from 0x460 with flags, match = count=(tok>>4)+2,
                 distance = table[tok & 0xf]
    mask: from mask_at, 1 byte/pixel, flags byte MSB first, literal 1 byte,
                 match = (u8 count-2, u8 distance-1)

usage:  python tools/engine_avg32_pdt.py list <dir>
        python tools/engine_avg32_pdt.py png <file.pdt> <out.png>
        python tools/engine_avg32_pdt.py grid <file.pdt>
"""
from __future__ import annotations

import math
import struct
import sys
from collections import Counter
from pathlib import Path


class Pdt:
    def __init__(self, raw: bytes) -> None:
        self.raw = raw
        kind = raw[:5]
        if kind not in (b"PDT10", b"PDT11"):
            raise ValueError("not a PDT10/PDT11 file")
        self.kind = "PDT10" if kind == b"PDT10" else "PDT11"
        self.width = struct.unpack_from("<I", raw, 0x0C)[0]
        self.height = struct.unpack_from("<I", raw, 0x10)[0]
        self.mask_at = struct.unpack_from("<I", raw, 0x1C)[0]
        self.pixels = self.width * self.height

    def decode(self) -> tuple[bytearray, bytes]:
        rgba = bytearray(self.pixels * 4)
        if self.kind == "PDT10":
            end = self.mask_at or len(self.raw)
            bgr = self._pdt10_colours(self.raw[0x20:end])
            for i in range(self.pixels):
                rgba[i * 4] = bgr[i * 3 + 2]
                rgba[i * 4 + 1] = bgr[i * 3 + 1]
                rgba[i * 4 + 2] = bgr[i * 3]
                rgba[i * 4 + 3] = 255
        else:
            idx = self._pdt11_indices()
            pal = self.raw
            for i, p in enumerate(idx):
                b, g, r = pal[0x20 + p * 4], pal[0x21 + p * 4], pal[0x22 + p * 4]
                rgba[i * 4] = r
                rgba[i * 4 + 1] = g
                rgba[i * 4 + 2] = b
                rgba[i * 4 + 3] = 255
        alpha = b""
        if self.mask_at:
            alpha = self._mask(self.raw[self.mask_at:])
            for i, a in enumerate(alpha):
                rgba[i * 4 + 3] = a
        return rgba, alpha

    def _pdt10_colours(self, buf: bytes) -> bytearray:
        out = bytearray()
        at = 0
        need = self.pixels * 3
        n = len(buf)
        while len(out) < need:
            flags = buf[at]
            at += 1
            for bit in range(8):
                if len(out) >= need:
                    break
                if flags & (0x80 >> bit):
                    out += buf[at:at + 3]
                    at += 3
                else:
                    token = buf[at] | (buf[at + 1] << 8)
                    at += 2
                    count = (token & 0x0F) + 1
                    dist = (token >> 4) + 1
                    src = len(out) - dist * 3
                    for _ in range(count):
                        if len(out) >= need:
                            break
                        out += out[src:src + 3]
                        src += 3
        assert at <= n, (at, n)
        return out

    def _pdt11_indices(self) -> bytearray:
        raw = self.raw
        end = self.mask_at or len(raw)
        table = list(struct.unpack_from("<16I", raw, 0x420))
        out = bytearray()
        at = 0x460
        need = self.pixels
        while len(out) < need:
            flags = raw[at]
            at += 1
            for bit in range(8):
                if len(out) >= need:
                    break
                if flags & (0x80 >> bit):
                    out.append(raw[at])
                    at += 1
                else:
                    tok = raw[at]
                    at += 1
                    count = (tok >> 4) + 2
                    dist = table[tok & 0x0F]
                    for _ in range(count):
                        if len(out) >= need:
                            break
                        out.append(out[len(out) - dist])
        assert at <= end, (at, end)
        return out

    def _mask(self, buf: bytes) -> bytearray:
        out = bytearray()
        at = 0
        need = self.pixels
        while len(out) < need:
            flags = buf[at]
            at += 1
            for bit in range(8):
                if len(out) >= need:
                    break
                if flags & (0x80 >> bit):
                    out.append(buf[at])
                    at += 1
                else:
                    low, high = buf[at], buf[at + 1]
                    at += 2
                    count = low + 2
                    dist = high + 1
                    for _ in range(count):
                        if len(out) >= need:
                            break
                        out.append(out[len(out) - dist])
        return out


def entropy(data: bytes) -> float:
    c = Counter(data)
    n = len(data)
    return -sum(v / n * math.log2(v / n) for v in c.values())


def cmd_list(argv: list[str]) -> int:
    d = Path(argv[0])
    rows = []
    for p in sorted(d.glob("*.PDT")):
        raw = p.read_bytes()
        try:
            img = Pdt(raw)
        except ValueError as exc:
            print("%-14s %10d  ERR %s" % (p.name, len(raw), exc))
            continue
        rows.append((img.width * img.height, p.name, len(raw), img.width, img.height,
                     img.mask_at, entropy(raw)))
    print("%-14s %9s %5s %5s %9s %6s" % ("name", "bytes", "w", "h", "mask_at", "H"))
    for _, name, n, w, h, mask, hh in rows:
        print("%-14s %9d %5d %5d %9d %6.2f" % (name, n, w, h, mask, hh))
    print("files:", len(rows))
    return 0


def cmd_png(argv: list[str]) -> int:
    from PIL import Image
    src = Path(argv[0])
    dst = Path(argv[1])
    img = Pdt(src.read_bytes())
    rgba, _ = img.decode()
    out = Image.frombytes("RGBA", (img.width, img.height), bytes(rgba))
    dst.parent.mkdir(parents=True, exist_ok=True)
    out.save(dst)
    print("%s -> %s  %dx%d  %s" % (src.name, dst, img.width, img.height, img.kind))
    return 0


def cmd_grid(argv: list[str]) -> int:
    """Row/column ink profile -> is this a glyph atlas with a regular grid?"""
    src = Path(argv[0])
    img = Pdt(src.read_bytes())
    rgba, alpha = img.decode()
    w, h = img.width, img.height
    # ink = not the most common colour, and (if masked) alpha > 0
    rows = [0] * h
    cols = [0] * w
    for y in range(h):
        base = y * w * 4
        for x in range(w):
            p = base + x * 4
            a = rgba[p + 3]
            if a == 0:
                continue
            if rgba[p] == 255 and rgba[p + 1] == 255 and rgba[p + 2] == 255:
                continue
            rows[y] += 1
            cols[x] += 1
    print("%s %dx%d %s mask=%d" % (src.name, w, h, img.kind, img.mask_at))
    print("ink rows:", sum(1 for r in rows if r))
    # runs of non-empty rows
    def runs(prof):
        out, start = [], None
        for i, v in enumerate(prof):
            if v and start is None:
                start = i
            elif not v and start is not None:
                out.append((start, i - start))
                start = None
        if start is not None:
            out.append((start, len(prof) - start))
        return out
    rr, cr = runs(rows), runs(cols)
    print("row runs:", len(rr), rr[:24])
    print("col runs:", len(cr), cr[:24])
    return 0


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 1
    cmd, rest = argv[0], argv[1:]
    return {"list": cmd_list, "png": cmd_png, "grid": cmd_grid}[cmd](rest)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
