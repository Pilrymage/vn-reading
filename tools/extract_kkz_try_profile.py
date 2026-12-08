#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Try a candidate CXDEC profile against several archives (hash = adler32 chunk)."""
from __future__ import annotations

import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from engine_cxdec_tjs import CxdecTjs  # noqa: E402
from engine_kirikiri_xp3z import read_entry, read_index  # noqa: E402

TJS = r"F:\Galgame\_extract\068-11 Eyes\11eyes\补丁\解密补丁\xp3filter.tjs"

ARCHIVES = {
    "11eyes_chs": r"F:\Galgame\_extract\068-11 Eyes\11eyes\补丁\解密补丁\11eyes_chs.xp3",
    "11eyes_data": r"F:\Galgame\_extract\068-11 Eyes\11eyes\data.xp3",
    "nine_data": r"F:\Galgame\_extract\069-9 Nine\9-nine-はるいろはるこいはるのかぜ\data.xp3",
    "atri_data": r"F:\Galgame\_extract\094-Atri My Dear Moments\ATRI -My Dear Moments- v1.3\data.xp3",
}


def score(pt: bytes) -> str:
    if not pt:
        return "empty"
    head = pt[:4]
    if head == b"\xff\xfe":
        try:
            t = pt.decode("utf-16-le")
            return f"UTF16LE {t[:60]!r}"
        except UnicodeDecodeError:
            pass
    try:
        t = pt.decode("utf-8")
        return f"UTF8 {t[:60]!r}"
    except UnicodeDecodeError:
        pass
    try:
        t = pt.decode("cp932")
        return f"CP932 {t[:60]!r}"
    except UnicodeDecodeError:
        return f"binary {pt[:24].hex()}"


def main():
    eng = CxdecTjs.from_tjs(TJS)
    print(f"ECB: {Path(TJS).name}  (11 Eyes 解密补丁)")
    for tag, path in ARCHIVES.items():
        p = Path(path)
        if not p.exists():
            print(f"\n## {tag}: missing")
            continue
        try:
            entries = read_index(p)
        except Exception as e:  # noqa: BLE001
            print(f"\n## {tag}: index error {e}")
            continue
        print(f"\n## {tag}: {len(entries)} entries, path={p.name}")
        picks = [e for e in entries if e["name"].lower().endswith((".tjs", ".ks", ".scn", ".csv"))]
        if not picks:
            picks = entries[1:4]
        for e in picks[:4]:
            try:
                blob = read_entry(p, e)
            except Exception as ex:  # noqa: BLE001
                print(f"   {e['name']}: read error {ex}")
                continue
            inp = blob
            if zlib and inp[:1] == b"x":
                try:
                    inp = zlib.decompress(inp)
                except zlib.error:
                    pass
            pt = eng.decrypt(inp, e["adler"])
            print(f"   {e['name'][:40]:42} size={e['size']:>8} -> {score(pt)}")


if __name__ == "__main__":
    main()
