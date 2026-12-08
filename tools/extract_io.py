#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Text extraction for 044-IO (``I/O revision II``, Regista, AdvHD/WillPluss "Rio.arc").

Why the old guess was wrong
---------------------------
This is **not** CatSystem2 KIF.  ``Rio.arc`` is the AdvHD ("WSC") script archive
used by the WillPluss / Pulltop / Regista family (GARbro calls the sibling
archive type ``ARC/Will``; ``DarthFly/advhd_ws2_tools`` documents the ``.ws2``
bytecode and the very same files are extracted from ``Rio.arc`` there).

Container (verified byte-exactly: index ends where data starts, last entry ends
exactly at EOF)::

    +0x00  u32        version = 1
    +0x04  char[4]    "WSC\\0"
    +0x08  u32        entry_count (287)
    +0x0C  u32        index_offset (16)
    entry (17 bytes):
        +0x00  char[9]  name, NUL padded ("AA00", "BD13", "TITLE", …)
        +0x09  u32      size
        +0x0D  u32      offset

    index_end = 16 + 287*17 = 0x131F = first data offset ✓
    max(offset+size) = 3461636 = file size ✓

Obfuscation
-----------
Every payload byte is **rotated right by 2 bits** (``(b>>2)|(b<<6)&0xff``).
This is exactly ``Binary.RotByteR(x, 2)`` in GARbro's ``ArcFormats/Will/ArcWILL.cs``
``DecodeScript``; un-rotating turns ``0C 04 …`` into ```` ``03 01`` … ```` and makes
layer names readable (``ADX10``, ``BGE01NA1``, ``SE_M010L``), which is the
byte-level proof that the rotation direction is right.

Bytecode / where the text lives (after un-rotating)
---------------------------------------------------
A script is a stream of ``string\\0`` runs interleaved with binary opcodes:

    \\x0f\\x0f<名字>\\0     SetDisplayName - speaker for the next line
    \\x0f<正文>\\0         narration / inner monologue
    “<台词>”%K%P\\0        spoken line of the last SetDisplayName

``%K``=line break, ``%P``=wait-for-click, ``%TSnnn<词>%TE``=glossary link,
``%Cxxxxxx``=colour, ``%LC/%WE/%AE/%FE/%FS/%N``=other commands.  Text is GBK
(this is the 2020 民间汉化 build: ``io_r2_chs.exe`` + ``patchchs.dll`` +
``Regfile.chs``; ``Rio.arc`` itself was rewritten 2020-05-04 by the patch).
"""
from __future__ import annotations

import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from emit import write_book      # noqa: E402

RIO = Path(r"F:\Galgame\_extract\044-IO\Ｉ／Ｏ‐revisionⅡ\Rio.arc")
ROOT = "044-IO"

RUN = re.compile(rb"[^\x00]+\x00")
CTRL = re.compile(r"[\x00-\x1f]")
# markup that carries no prose.  Observed in this build:
#   %K %P (line break / wait), %N %LF %LC %WE %AE %FE %FS (box & fx),
#   %Cxxxxx.. (colour, 4-6 hex), %TSnnn<term>%TE / %AS00 / %T030 (glossary refs),
#   %O %p %W %XE %200 (one-shot single-letter commands)
TOK_TERM = re.compile(r"%TS\d{3}|%TE")
TOK_COLOR = re.compile(r"%C[0-9A-Fa-f]{4,6}")
TOK_REF = re.compile(r"%[A-Z]{1,2}\d{2,3}")
TOK_SIMPLE = re.compile(r"%(?:K|P|N|LF|LC|WE|AE|FE|FS|XE|[A-Za-z]|\d{1,3})(?![0-9A-Za-z])")
CJK = re.compile(r"[\u3400-\u9fff]")
ASCII_LETTER = re.compile(r"[A-Za-z]")


def unrot(raw: bytes) -> bytes:
    """Undo the per-byte rotate-right-by-2 protection."""
    return bytes((((b >> 2) | (b << 6)) & 0xFF) for b in raw)


def read_index(data: bytes) -> list[tuple[str, int, int]]:
    if data[4:8] != b"WSC\0":
        raise ValueError("not a WSC archive")
    count = struct.unpack_from("<I", data, 8)[0]
    index_off = struct.unpack_from("<I", data, 12)[0]
    out = []
    for i in range(count):
        base = index_off + i * 17
        name = data[base:base + 9].split(b"\0")[0].decode("ascii", "replace")
        size, off = struct.unpack_from("<II", data, base + 9)
        out.append((name, size, off))
    return out


def clean(text: str) -> str:
    text = CTRL.sub("", text)
    text = TOK_TERM.sub("", text)
    text = TOK_COLOR.sub("", text)
    text = TOK_REF.sub("", text)
    text = TOK_SIMPLE.sub("", text)
    text = text.replace("\u3000", " ")
    if "%" in text:
        text = re.sub(r"%(?![0-9])", "", text)
    return text.strip()


def strip_quotes(t: str) -> str:
    changed = True
    while changed and len(t) >= 2:
        changed = False
        if t[0] in "“‘「『\"":
            t = t[1:]
            changed = True
        if t and t[-1] in "”’」』\"":
            t = t[:-1]
            changed = True
        t = t.strip()
    return t


def collect() -> tuple[list[dict], dict]:
    data = RIO.read_bytes()
    entries = read_index(data)
    records: list[dict] = []
    stats = dict(entries=len(entries), scripts_with_text=0, name_runs=0,
                 speech=0, narration=0, junk=0)
    for name, size, off in entries:
        blob = unrot(data[off:off + size])
        pending = ""
        got_text = False
        for m in RUN.finditer(blob):
            raw = m.group()[:-1]
            if raw.startswith(b"\x0f\x0f"):
                pending = clean(raw.decode("gbk", "replace").lstrip("\x0f"))
                # same sanity rule emit.normalise() applies, but decided here so
                # an unusable name degrades to narration instead of an orphan line
                if len(pending) > 24 or pending[:1] in "{}$@#%" or not pending:
                    pending = ""
                stats["name_runs"] += 1
                continue
            # every real message ends with the %K%P (break / wait) token; binary
            # runs that happen to decode as GBK never do, which is the cleanest
            # junk filter available without re-implementing the whole opcode VM.
            if b"%K%P" not in raw:
                stats["junk"] += 1
                continue
            if raw.startswith(b"\x0f"):
                body = clean(raw[1:].decode("gbk", "replace"))
            else:
                try:
                    body = strip_quotes(clean(raw.decode("gbk")))
                except UnicodeDecodeError:
                    stats["junk"] += 1
                    continue
            if not (CJK.search(body) or ASCII_LETTER.search(body)):
                stats["junk"] += 1
                continue
            if raw.startswith(b"\x0f"):
                records.append({"kind": "narration", "speaker": "", "text": body})
                stats["narration"] += 1
                pending = ""
            else:
                records.append({"kind": "speech" if pending else "narration",
                                "speaker": pending, "text": body})
                stats["speech" if pending else "narration"] += 1
            got_text = True
        if got_text:
            stats["scripts_with_text"] += 1
    return records, stats


def main() -> None:
    records, stats = collect()
    note = (
        "Rio.arc = AdvHD/WillPluss WSC 容器（u32 ver + 'WSC\\0' + count 287 + 条目表 17 字节："
        "name[9]+u32 size+u32 offset）。条目被逐字节 ROTR2 保护（等价 GARbro "
        "ArcWILL.DecodeScript 的 RotByteR(2)），解保护后是 WS2 式字节码字符串流："
        "\\x0f\\x0f<名字>\\0 设说话人、\\x0f<正文>\\0 旁白、“<台词>”%K%P\\0 台词。"
        "正文为 GBK 简体中文，来自 2020 民间汉化（io_r2_chs.exe/patchchs.dll，Rio.arc 本身 2020-05-04 被改写），"
        "故为熟肉。%K%P/%TSnnn..%TE/%Cxxxxxx/%N 等控制记号已清除。"
        "上一轮把 Rio.arc 当作 CatSystem2 KIF 是误判：本作无 .kif/.int 脚本，"
        "Rio.arc 头也不是 'KIF\\0'。"
    )
    write_book(root=ROOT, records=records, file="Rio.arc",
               codec="gbk", engine="advhd/wsc (rot-2 protected)",
               note=note)
    print("stats:", stats)


if __name__ == "__main__":
    main()
