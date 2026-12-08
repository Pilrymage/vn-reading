#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""AI5WIN `.ARC` reader + Silky LZSS, for YU-NO (AliceSoft AI5).

Archive layout (confirmed on YU-NO / vMES.ARC and MES.ARC; the same shape and
keys are documented by TesterTesterov's AI5WINArcTool):

    u32 entry_count
    per entry (28 bytes for YU-NO):
        char name[20]      XOR 0x03, NUL padded
        u32  packed_size   XOR key2   (0x33656755 for this title)
        u32  data_offset   XOR key3   (0x68820811 for this title)
    then the packed payloads, each decoded by Silky's LZSS

Why the previous round failed: the sizes/offsets in the index are XOR-masked
with two constants, so 903*28 parsed "fine" but pointed at nothing; and the
payload is neither zlib nor a raw LZSS stream — it is Silky's LZSS, whose flag
byte is consumed LSB-first with a 0xff00 sentinel.

LZSS parameters (classic Okumura variant, as used by Silky/AI5WIN):
    N = 4096 window, F = 18 max match, threshold = 2
    flags LSB first; 1 = literal, 0 = (offset:12, length:4+threshold+1)
"""
from __future__ import annotations

import struct
from pathlib import Path

NAME_BYTES = 20
NAME_XOR = 0x03

# key pairs seen in AI5WIN titles; YU-NO uses the second one
KNOWN_KEYS = (
    (95, 1182992201, 391284862),
    (3, 0x33656755, 0x68820811),
    (0x55, 0xAA55AA55, 0x55AA55AA),
)


def lzss_decode(buf: bytes, N: int = 4096, F: int = 18, threshold: int = 2) -> bytes:
    """Silky/AI5WIN LZSS decode."""
    out = bytearray()
    r = N - F
    text = bytearray(N)
    flags = 0
    pos = 0
    n = len(buf)
    while True:
        flags >>= 1
        if (flags & 0x100) == 0:
            if pos >= n:
                break
            flags = buf[pos] | 0xFF00
            pos += 1
        if flags & 1:
            if pos >= n:
                break
            c = buf[pos]
            pos += 1
            out.append(c)
            text[r] = c
            r = (r + 1) & (N - 1)
        else:
            if pos + 1 >= n:
                break
            i = buf[pos]
            j = buf[pos + 1]
            pos += 2
            i |= (j & 0xF0) << 4
            j = (j & 0x0F) + threshold
            for k in range(j + 1):
                c = text[(i + k) & (N - 1)]
                out.append(c)
                text[r] = c
                r = (r + 1) & (N - 1)
    return bytes(out)


class Ai5Arc:
    def __init__(self, path, keys: tuple[int, int] | None = None):
        self.path = Path(path)
        self.buf = self.path.read_bytes()
        self.count = struct.unpack_from("<I", self.buf, 0)[0]
        if self.count <= 0 or 4 + self.count * 28 > len(self.buf):
            raise ValueError(f"{self.path.name}: implausible entry count {self.count}")
        keys = keys or self._detect_keys()
        self.keys = keys
        self.entries = []
        for i in range(self.count):
            rec = self.buf[4 + i * 28: 4 + (i + 1) * 28]
            name = bytes(c ^ NAME_XOR for c in rec[:NAME_BYTES]).split(b"\x00")[0]
            csize = struct.unpack_from("<I", rec, 20)[0] ^ keys[0]
            off = struct.unpack_from("<I", rec, 24)[0] ^ keys[1]
            self.entries.append({
                "index": i,
                "name": name.decode("cp932", "replace"),
                "csize": csize,
                "offset": off,
            })

    def _detect_keys(self) -> tuple[int, int]:
        """Pick the key pair whose decoded offsets start right after the index."""
        want = 4 + self.count * 28
        for _, k2, k3 in KNOWN_KEYS:
            offs = [struct.unpack_from("<I", self.buf, 4 + i * 28 + 24)[0] ^ k3
                    for i in range(min(4, self.count))]
            if offs and offs[0] == want:
                return (k2, k3)
        raise ValueError(f"{self.path.name}: no known key pair matches")

    def packed(self, entry: dict) -> bytes:
        return self.buf[entry["offset"]:entry["offset"] + entry["csize"]]

    def read(self, entry: dict) -> bytes:
        return lzss_decode(self.packed(entry))


def main(argv: list[str]) -> int:
    if not argv:
        print("usage: engine_ai5.py <file.ARC> [name-filter]")
        return 1
    arc = Ai5Arc(argv[0])
    print(f"{arc.path.name}: {arc.count} entries, keys={tuple(hex(k) for k in arc.keys)}")
    for e in arc.entries[:10]:
        print(f"  [{e['index']:4d}] {e['name']:<20} csize={e['csize']:>8} off=0x{e['offset']:x}")
    if len(argv) > 1:
        for e in arc.entries:
            if argv[1].lower() in e["name"].lower():
                d = arc.read(e)
                print(f"--- {e['name']} -> {len(d)} bytes; head: {d[:48].hex(' ')}")
                break
    return 0


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv[1:]))
