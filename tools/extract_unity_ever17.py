#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Ever17 (KID LNK container) script extractor.

``script.dat`` (and every ``.dat`` here) is a KID ``LNK`` archive::

    "LNK\\0" + u32 count
    count * { char name[24]; u32 size; u32 unknown; }      <- 32-byte entries
    payload, concatenated in entry order

Each ``*.scr`` is a flat record stream; every text record starts with the
marker ``02 03 00 0e 05 80 00 00`` (bytes 9..: flag then the body) and is
GBK/``gb18030`` encoded.  Speaker lines carry the name inside ``【】``.

The Simplified-Chinese patch (``Ever17-PC免CD简中补丁``) replaces ``script.dat``
with a translated one, so this reads the patched container.
"""
from __future__ import annotations

import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from emit import write_book  # noqa: E402

ROOT = "019-Ever 17"
EXTRACT = Path(r"F:\Galgame\_extract\019-Ever 17")
SCRIPT = EXTRACT / "Ever17" / "script.dat"

# record separator: two spellings are used inside one file
#   02 03 00 0e 05 80 00 00   and   02 03 0e 05 80 00 00
MARK = re.compile(rb"\x02\x03\x00?\x0e\x05\x80\x00\x00")
# inline speaker marker inside a record body: engine id + 【name】
BANNER = re.compile(r"([A-Z][0-9][A-Z][0-9]{3})?【([^】]{1,20})】")
# engine control bytes that survive inside a body
CTRL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f]")
# same, minus the ones used as separators between merged records
SEP = re.compile("[\x02\x03\x0e\x05\x80]")
# script opcodes that leak in after a text record (BG24A3TU01ADMTU11AD...)
OPCODE = re.compile(r"[A-Z][A-Z0-9_]{7,}")


def strip_opcodes(txt: str) -> str:
    m = OPCODE.search(txt)
    if m and sum(c.isdigit() for c in m.group(0)) >= 3:
        txt = txt[:m.start()]
    return txt

# chapter order for the narrative
ORDER = ["s_1a.scr", "s_1a2.scr", "s_1b.scr", "s_1c.scr", "s_2a.scr", "s_2b.scr"]


def parse_lnk(path: Path) -> list[tuple[str, bytes]]:
    b = path.read_bytes()
    if b[:4] != b"LNK\0":
        raise SystemExit(f"{path}: not a LNK container ({b[:4]!r})")
    n = struct.unpack("<I", b[4:8])[0]
    ents = []
    for i in range(n):
        o = 24 + i * 32
        name = b[o:o + 24].split(b"\0")[0].decode("latin-1")
        size, _unk = struct.unpack("<II", b[o + 24:o + 32])
        ents.append((name, size))
    data = 24 + n * 32
    out = []
    for name, size in ents:
        out.append((name, b[data:data + size]))
        data += size
    return out


def split_records(blob: bytes) -> list[bytes]:
    parts = MARK.split(blob)
    return [p for p in parts[1:] if p]


def clean_body(raw: bytes) -> str:
    txt = CTRL.sub("", raw.decode("gb18030", "replace"))
    txt = SEP.sub("", txt)
    txt = txt.replace("\ufffd", "")
    txt = strip_opcodes(txt)
    txt = re.sub(r"[ \t]+", " ", txt)
    return txt.strip()


def emit_body(body: str, out: list[dict]) -> None:
    """Split a body on inline `【name】` markers into speech / narration."""
    pos = 0
    for m in BANNER.finditer(body):
        head = strip_opcodes(body[pos:m.start()]).strip()
        if len(head) >= 2:
            out.append({"kind": "narration", "speaker": "", "text": head})
        speaker = m.group(2)
        rest_start = m.end()
        nxt = BANNER.search(body, rest_start)
        chunk = body[rest_start:nxt.start() if nxt else len(body)]
        chunk = strip_opcodes(chunk).strip()
        if len(chunk) >= 1:
            kind = "speech" if len(speaker) <= 12 else "narration"
            out.append({"kind": kind,
                        "speaker": speaker if kind == "speech" else "",
                        "text": chunk})
        pos = nxt.start() if nxt else len(body)
        if nxt is None:
            break
    tail = strip_opcodes(body[pos:]).strip()
    if len(tail) >= 2:
        out.append({"kind": "narration", "speaker": "", "text": tail})


def main() -> None:
    members = dict(parse_lnk(SCRIPT))
    records: list[dict] = []
    used = []
    names = [n for n in ORDER if n in members] + [
        n for n in members if n not in ORDER and n.startswith("s_")
    ]
    for name in names:
        blob = members[name]
        recs = split_records(blob)
        if len(recs) < 20:
            continue
        used.append((name, len(recs)))
        records.append({"kind": "part", "speaker": "", "text": name.replace(".scr", "")})
        for raw in recs:
            body = clean_body(raw)
            if len(body) < 2:
                continue
            emit_body(body, records)

    write_book(
        root=ROOT,
        records=records,
        file="Ever17/script.dat",
        codec="gb18030",
        engine="kid-lnk",
        title="Ever 17",
        note="KID LNK 容器；简体中文补丁版 script.dat。记录标记 02 03 00 0e 05 80 00 00。",
    )
    for name, n in used:
        print(f"  {name:<14} {n:>6}")


if __name__ == "__main__":
    main()
