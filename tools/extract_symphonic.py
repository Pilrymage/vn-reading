#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Text extraction for 093-Symphonic Rain (Kogado "Hypatia" engine, Steam CN build).

Pipeline
--------
1. ``Script_Cn.pak`` is a **HyPack** archive (see ``engine_hy_pack.py``).
   Every ``.kgo`` entry is Cocotte-compressed (type 2), so it is decoded in
   memory - nothing is written to disk.
2. A ``.kgo`` file is a small container:

       +0x00  "SR10"                       magic
       +0x04  u32                          total length
       +0x08  u32                          script id
       +0x0C  u32                          checksum
       +0x10  u32 =0x40                    header size
       ...    (start,size,count) triples:  code / name-table / string-pool
       +0x34  u32 pool offset
       +0x38  u32 pool size
       +0x3C  u32 pool string count

   The pool is a flat chain of blocks: ``u16 block_len`` + UTF-8 bytes +
   NUL padding, ``block_len`` counting the 2-byte prefix.  Verified: the chain
   lands exactly on ``pool_offset + pool_size`` for all 180 non-empty scripts.
3. The pool stores **display strings** only, in script order, and speakers are
   in-band as ``【库里斯】`` lines.  Wrapped lines are separate blocks, so
   fragments are merged back when the previous line has no terminal punctuation.

The 2019 Steam build ships an official Simplified-Chinese localisation, so this
is 熟肉 (中文) - no patch hunting needed.
"""
from __future__ import annotations

import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from emit import write_book                       # noqa: E402
from engine_hy_pack import HyPack                 # noqa: E402

BASE = Path(r"F:\Galgame\_extract\093-Symphonic Rain\Symphonic Rain")
PAK = BASE / "Script_Cn.pak"
ROOT = "093-Symphonic Rain"

NAME_LINE = re.compile(r"^【(.{1,16})】$")
CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]")
LETTER = re.compile(r"[A-Za-z]")
# a block that is nothing but punctuation/quote debris belongs to the line before
FRAGMENT = re.compile(r"^[。、，！？…‥─―\-～~」』）】\s]{1,4}$")
# terminal punctuation: after these a new pool string starts a new paragraph
END_CHARS = "。！？…‥─―」』）】？！"
OPEN_QUOTES = "「『（(【"
CLOSE_QUOTES = "」』）)】"


def pool_of(data: bytes) -> list[str] | None:
    """Parse the display-string pool of one .kgo; None when the header lies."""
    if data[:4] != b"SR10" or len(data) < 0x40:
        return None
    u = struct.unpack_from("<16I", data, 0)
    start, size, count = u[13], u[14], u[15]
    if size == 0:
        return []
    if start < 0x40 or size < 2 or start + size > len(data) or count == 0:
        return None
    pos, end = start, start + size
    out: list[str] = []
    while pos + 2 <= end and len(out) < count:
        n = int.from_bytes(data[pos:pos + 2], "little")
        if n < 2 or pos + n > end:
            return None
        body = data[pos + 2:pos + n].rstrip(b"\0")
        try:
            out.append(body.decode("utf-8"))
        except UnicodeDecodeError:
            return None
        pos += n
    if pos != end:
        return None
    return out


def strip_quotes(text: str) -> str:
    """Drop wrapping quotation marks once the whole line has been reassembled."""
    t = text.strip()
    changed = True
    while changed and t:
        changed = False
        if t[0] in OPEN_QUOTES:
            t = t[1:].lstrip()
            changed = True
        if t and t[-1] in CLOSE_QUOTES:
            t = t[:-1].rstrip()
            changed = True
    return t


def collect() -> tuple[list[dict], dict]:
    pak = HyPack(PAK)
    scripts = []
    for e in pak.entries:
        if not e.name.lower().endswith(".kgo"):
            continue
        num = re.sub(r"\D", "", e.name) or "0"
        scripts.append((int(num), e.name, e))
    scripts.sort()

    records: list[dict] = []
    files_with_text = 0
    files_empty = 0
    dropped = 0
    for num, name, entry in scripts:
        pool = pool_of(pak.read(entry))
        if pool is None:
            raise RuntimeError("%s: string pool does not match its header" % name)
        if not pool:
            files_empty += 1
            continue
        files_with_text += 1
        speaker = ""
        for raw in pool:
            body = raw.replace("\u3000", " ").strip()
            if not body:
                dropped += 1
                continue
            m = NAME_LINE.match(body)
            if m:
                speaker = m.group(1).strip()
                continue
            if not (CJK.search(body) or LETTER.search(body)):
                dropped += 1
                continue
            if re.fullmatch(r"[\x00-\x1f]+", body):
                dropped += 1
                continue
            if body.startswith(("「", "『")):
                kind = "speech" if speaker else "narration"
            else:
                kind = "narration"
            if not strip_quotes(body):
                dropped += 1
                continue
            # merge hard-wrapped fragments back into one paragraph.  A wrapped
            # tail carries no opening quote even when the head was a speech, so
            # "no opening quote" also allows merging into the previous speaker.
            if records:
                prev = records[-1]
                same = prev["kind"] == kind and prev["speaker"] == speaker
                if ((same or not body.startswith(("「", "『", "“")))
                        and (prev["text"][-1] not in END_CHARS or FRAGMENT.match(body))):
                    prev["text"] += body
                    continue
            records.append({"kind": kind, "speaker": speaker if kind == "speech" else "",
                            "text": body})

    # quotes can only be stripped once wrapped lines are back together
    for rec in records:
        rec["text"] = strip_quotes(rec["text"])
    records = [r for r in records if r["text"]]

    meta = dict(scripts=len(scripts), files_with_text=files_with_text,
                files_empty=files_empty, dropped=dropped)
    return records, meta


def main() -> None:
    records, meta = collect()
    note = (
        "Script_Cn.pak = HyPack(ver 3.0) 容器，186 个 .kgo 全部 Cocotte 压缩（type 2），"
        "内存解码不落盘。每个 .kgo 是 SR10 容器：头 0x40 + 代码段 + 场景名表 + 显示字符串池"
        "（u16 块长 + UTF-8 + NUL 填充），字符串池偏移/长度/条数取自头 +0x34/+0x38/+0x3C，"
        "180 个脚本的字符串链精确落在 pool_offset+pool_size 上。"
        "说话人在池内以【名字】行内联，换行是按字节宽硬折的独立块，已按「上一行无句末标点」回拼。"
        f"空脚本 {meta['files_empty']} 个（scr0180/183 仅有场景名、scr9000=LC测试、scr9999=SE测试）。"
        "2019 Steam 版自带官方简体中文本地化，故为熟肉。"
    )
    write_book(
        root=ROOT,
        records=records,
        file="Script_Cn.pak!*.kgo",
        codec="utf-8",
        engine="kogado-hypatia/hypack+cocotte",
        note=note,
    )
    print("meta:", meta)


if __name__ == "__main__":
    main()

