# -*- coding: utf-8 -*-
"""037-Iwaihime / 祝姬  (iw2 engine, 07th Expansion x Ryukishi07, Steam worldwide)

Pipeline
--------
    data/l/<0..3>.m  =  u32 decompressed_size + LZSS bitstream   -> VM module
    module = header[N x 16B: u32 block_offset + 12 zero] + N blocks
    block  = u32 table_bytes + u32 offsets[]  (block-relative, pool starts
             exactly at table end)  then the string pool
    pool   = NUL-terminated strings, UTF-8 for the Chinese files

0.m = Japanese (Shift-JIS), 1.m = English, 2.m = 简体中文, 3.m = 繁體中文.
Same script, four language builds.  This extractor takes 2.m.

Speaker handling: block 0 opens with a contiguous run of `【名前】` entries =
the name table (91 entries) and they are *not* inline.  Elsewhere (block 1)
`【名前】` entries do appear inline right before the line they belong to, so
those are used as the speaker of the following dialogue lines.
"""
from __future__ import annotations

import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from engine_iwai_lzss import decode_blob  # noqa: E402

BASE = r"F:\Galgame\_extract\037-Iwaihime\Iwaihime"
ROOT = "037-Iwaihime"
SRC = "data/l/2.m"

CJK = re.compile(r"[\u3000-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uff01-\uff60]")
BRACKET = re.compile(r"^【(.{1,16})】$")
CHAPTERS = {"咒姬", "幻姬", "歌姬", "痕姬", "祝姬", "结姬"}


def parse_blocks(data: bytes):
    hdr = struct.unpack_from("<I", data, 0)[0]
    n = hdr // 16
    offs = sorted({struct.unpack_from("<I", data, i * 16)[0] for i in range(n)})
    offs = [o for o in offs if 0 < o < len(data)]
    blocks = []
    for i, base in enumerate(offs):
        end = offs[i + 1] if i + 1 < len(offs) else len(data)
        size = struct.unpack_from("<I", data, base)[0]
        entries = []
        if 4 <= size < end - base and size % 4 == 0:
            cnt = size // 4 - 1
            if 0 < cnt < 200000:
                entries = [size] + [struct.unpack_from("<I", data, base + 4 + 4 * k)[0]
                                    for k in range(cnt)] + [end - base]
        blocks.append((base, end, entries))
    return blocks


def block_raw_lines(data: bytes, base: int, end: int, entries):
    if not entries:
        out = []
        for m in re.finditer(rb"[^\x00]+", data[base:end]):
            out.append(m.group())
        return out
    out = []
    for i in range(len(entries) - 1):
        a, b = base + entries[i], base + entries[i + 1]
        if not (base <= a < b <= end + 16):
            continue
        out.append(data[a:b].rstrip(b"\x00"))
    return out


def clean(raw: bytes):
    try:
        s = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if "\x00" in s or "\ufffd" in s:
        return None
    s = s.replace("\r", "").replace("\u3000", " ").replace("%N", " ")
    s = re.sub(r"[ \t]{2,}", " ", s).strip()
    if not s:
        return None
    if len(CJK.findall(s)) == 0 and len(s) < 6:
        return None
    return s


def build():
    path = os.path.join(BASE, SRC.replace("/", "\\"))
    raw = open(path, "rb").read()
    dst, data, used = decode_blob(raw)
    print(f"{SRC}  {len(raw)} B -> {len(data)} B (declared {dst}, consumed {used})")

    blocks = parse_blocks(data)
    records: list[dict] = []
    names: list[str] = []
    speaker = ""
    stats = []
    for bi, (base, end, ent) in enumerate(blocks):
        lines = block_raw_lines(data, base, end, ent)
        kept = 0
        in_name_table = bi == 0
        for raws in lines:
            s = clean(raws)
            if s is None:
                continue
            m = BRACKET.match(s)
            if m:
                nm = m.group(1)
                if in_name_table:
                    if nm not in names:
                        names.append(nm)
                    continue
                # inline name -> header name table finished long ago
                if nm in names:
                    speaker = nm
                    continue
                names.append(nm)
                speaker = nm
                continue
            if in_name_table:
                in_name_table = False          # first non-name entry ends the table
            if s in CHAPTERS:
                records.append({"kind": "part", "speaker": "", "text": s})
                speaker = ""
                stats.append((bi, "part", s))
                continue
            if s.startswith("「"):
                records.append({"kind": "speech" if speaker else "text",
                                "speaker": speaker, "text": s})
            else:
                records.append({"kind": "narration", "speaker": "", "text": s})
            kept += 1
        print(f"  block {bi} @0x{base:x}: kept {kept} lines")
    print(f"names={len(names)} records={len(records)}")
    return records, names


def main():
    records, names = build()
    chars = sum(len(r["text"]) for r in records if r["kind"] in ("narration", "text", "speech"))
    speech = sum(1 for r in records if r["kind"] == "speech")
    parts = [r["text"] for r in records if r["kind"] == "part"]
    print(f"records={len(records)} chars={chars} speech={speech} parts={parts}")
    for r in records[:4]:
        print("  ", r["kind"], repr(r["text"][:60]))
    if "--write" in sys.argv:
        from emit import write_book
        write_book(
            root=ROOT,
            records=records,
            file=SRC,
            codec="utf-8",
            engine="iw2-lzss",
            title="祝姬",
            note=("Steam 全球版 data/l/*.m 是同一剧本的四语版本（0=日文 SJIS、1=英文、"
                  "2=简体、3=繁体），取 2.m 简体。每文件 4 块，块 = u32 表长 + 块内绝对"
                  "偏移表 + NUL 结尾 UTF-8 字符串池。块 0 开头的 91 条【人名】是名字表；"
                  "块 1 里的【人名】是行内说话人标记，已用于 speech 归属；块 0 没有行内"
                  "标记，那里的「」台词按 text 落盘（引擎用操作码设说话人，池里查不到）。"),
        )


if __name__ == "__main__":
    main()
