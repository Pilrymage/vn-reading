#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe a KIF archive (KiriKiri's older `.int` container).

`.int` files in Himawari / Island / Newton are not SIG's LiveMaker despite the
shared extension: the magic is `KIF\\x00`, which is KiriKiri's KIF container.
Layout (performat):

    "KIF\\x00"
    u32  index size
    ...  index ...
    ...  data, usually zlib per entry ...
"""
from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path


def probe(path: Path) -> dict:
    raw = path.read_bytes()
    out = {"file": path.name, "size": len(raw), "magic": raw[:4].decode("latin-1")}
    if raw[:4] != b"KIF\x00":
        out["ok"] = False
        return out
    idx_size = struct.unpack_from("<I", raw, 4)[0]
    out["index_size"] = idx_size
    body = raw[8 : 8 + min(idx_size, 4096)]
    out["index_head"] = body[:48].hex()
    # entries often start with a u32 name length then a CP932 name
    if len(body) > 8:
        n = struct.unpack_from("<I", body, 0)[0]
        if 0 < n < 200:
            try:
                out["first_name"] = body[4 : 4 + n].decode("cp932")
            except UnicodeDecodeError:
                pass
    # is the data area zlib?
    data_at = 8 + idx_size
    if data_at < len(raw) - 4:
        seg = raw[data_at : data_at + 4096]
        try:
            zlib.decompressobj().decompress(seg)
            out["data_zlib"] = True
        except zlib.error:
            out["data_zlib"] = False
        out["data_head"] = seg[:16].hex()
    return out


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        print(probe(Path(arg)))
