#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract Kana ~Imouto~ (105) from the Ikura GDL `.ISF` scripts.

The install is the Chinese re-release "加奈…欢迎回来!!": the patch ships both
`KANACHS.EXE` (carries the Ikura secret table) and a patched `ISC` archive whose
`ED*.ISF` scripts are GBK Chinese.  `ISF` holds the untouched Japanese scripts,
kept here only as a cross-check.

Usage: python extract_light_kana.py
"""
from __future__ import annotations

import re
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from engine_misc_ikura import decrypt_isf, find_secret, text_lines  # noqa: E402
from emit import write_book  # noqa: E402

ROOT = Path(r"F:\Galgame\_extract\105-Kana Imouto\加奈…欢迎回来!!")
CJK = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")
SPEAKER = re.compile(r"^(.{1,10}?)：「(.*)」$", re.S)
CTRL = re.compile(r"[\x00-\x08\x0b-\x1f]")


def mpx_entries(data: bytes) -> list[tuple[str, int, int]]:
    if data[:8] != b"SM2MPX10":
        raise ValueError("not a SM2MPX10 archive")
    count = struct.unpack_from("<I", data, 8)[0]
    out = []
    off = 0x20
    for _ in range(count):
        name = data[off:off + 12].split(b"\x00")[0].decode("cp932", "replace")
        noff, size = struct.unpack_from("<II", data, off + 12)
        out.append((name, noff, size))
        off += 20
    return out


def clean(s: str) -> str:
    s = CTRL.sub("", s).replace("\u3000", " ").strip()
    return re.sub(r"[ \t]{2,}", " ", s)


def build(archive: str = "ISC") -> tuple[list[dict], dict]:
    exe = (ROOT / "KANACHS.EXE").read_bytes()
    secret = find_secret(exe)
    data = (ROOT / archive).read_bytes()
    entries = mpx_entries(data)
    records: list[dict] = []
    stats = {"files": 0, "lines": 0, "voice": 0, "speaker_named": 0, "zh": 0}
    for name, off, size in entries:
        if not name.upper().endswith(".ISF"):
            continue
        blob = data[off:off + size]
        body = decrypt_isf(blob, secret)
        lines = text_lines(body)
        if not lines:
            continue
        stats["files"] += 1
        records.append({"kind": "part", "speaker": "", "text": Path(name).stem})
        for voice, raw in lines:
            line = clean(raw)
            if not line:
                continue
            stats["lines"] += 1
            if CJK.search(line):
                stats["zh"] += 1
            m = SPEAKER.match(line)
            if m:
                who = clean(m.group(1)).replace(" ", "")
                records.append({"kind": "speech", "speaker": who, "text": "「" + m.group(2) + "」"})
                stats["speaker_named"] += 1
            else:
                records.append({"kind": "narration", "speaker": "", "text": line})
            if voice:
                stats["voice"] += 1
    return records, stats


def main() -> int:
    records, stats = build("ISC")
    out = write_book(
        root="105-Kana Imouto",
        records=records,
        file="ISC (SM2MPX10) -> ED*.ISF (Ikura GDL, SECRETFILTER100a)",
        codec="gbk",
        engine="ikura-gdl",
        note="中文重制版 '加奈…欢迎回来!!' 的汉化 ISC 脚本；说话人取自正文中的“名字：「台词」”前缀。",
    )
    print(stats)
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
