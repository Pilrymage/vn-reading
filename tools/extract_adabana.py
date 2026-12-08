#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""038-Adabana Odd Tales -> Simplified Chinese book out of `data.arc`.

The engine is GSIWin (Silky's Plus line): `.arc` container, LZSS payload.  Two
things had to be understood before any text showed up:

1. the archive header is the **index byte length**, and the three per-record
   integers are **big endian** `(size, decsize, offset)` -- see
   `engine_liarsoft_gsi.read_arc`, whose contiguity self-check (last record ends
   exactly at EOF) is what proves the field order;
2. `script.arc` holds only *logic*: 52 `.MES` files whose opcode walk lands
   exactly on EOF and which contain zero `Msg` (0x0A) opcodes, i.e. no prose at
   all.  The scenario lives in `data.arc` as `StringMap` tables, and every scene
   ships four times (Simplified Chinese, Traditional Chinese, English and
   Japanese), so this title has an **official Simplified Chinese script** and the
   book is real 熟肉 rather than a Japanese 生肉.

Scene order comes from the archive index: the obfuscated names of the four
translations of one scene differ only in the language marker, and the counter
part of the name sorts ascending, so index order is reading order.  The counter
also groups the scenes (see `VOLUMES`), which is what the `part` headings use.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from emit import write_book
from engine_liarsoft_gsi import (classify_language, lzss_decompress,
                                 parse_stringmap, read_arc)

GAME = Path(r"F:\Galgame\_extract\038-Adabana Odd Tales\Adabana Odd Tales")
ROOT = "038-Adabana Odd Tales"

# name[2] of the obfuscated record name -> (volume heading, volume note).
# The mapping is the archive's own ordering; the picture-book titles in the
# headings are the ones the Chinese text itself names (《开花爷爷》 etc.).
VOLUMES = {
    "%": "序章 · 夜行列车",
    "&": "序章 · 深秋的森林与旧仓库",
    "'": "第一巻 · 开花爷爷",
    "(": "第二巻 · 龙宫",
    ")": "第三巻 · 瓜子姬",
    "*": "第四巻 · 桃太郎",
}

ESCAPE = re.compile(r"\\[nirt]")


def clean(text: str) -> str:
    """Drop the engine's inline escapes and normalise the ideographic space."""
    text = ESCAPE.sub("", text)
    text = text.replace("\\i", "")
    text = text.replace("\u3000", " ")
    text = text.replace("\r", " ").replace("\n", " ")
    return re.sub(r"\s{2,}", " ", text).strip()


def kind_of(text: str) -> str:
    """`speech` for a quoted line, `text` for a picture-book page, else narration."""
    body = text.strip()
    if (body.startswith("“") and body.endswith("”")) or (
            body.startswith("「") and body.endswith("」")):
        return "speech"
    if body.startswith("【") and body.endswith("】"):
        return "text"
    return "narration"


def main() -> dict:
    entries, blob = read_arc(GAME / "data.arc")
    maps = []
    for index, (name, size, decsize, offset) in enumerate(entries):
        raw = lzss_decompress(blob[offset:offset + size], capacity=decsize)
        strings = parse_stringmap(raw)
        if not strings:
            continue
        maps.append(dict(index=index, name=name, size=size, decsize=decsize,
                         lang=classify_language(strings), strings=strings))
    counts = {}
    for m in maps:
        counts[m["lang"]] = counts.get(m["lang"], 0) + 1

    # Story maps are the `F$...` family; `C7D...` is the name table and
    # `FMHJ...` / `GNIK...` are the UI help strings (both excluded).
    story = [m for m in maps if m["lang"] == "ZH-HANS" and m["name"].startswith("F$")]
    names = next((m for m in maps
                  if m["lang"] == "ZH-HANS" and m["name"].startswith("C7D")), None)
    if not story:
        raise SystemExit("no Simplified Chinese story maps found")
    story.sort(key=lambda m: m["index"])

    records: list[dict] = []
    records.append({"kind": "part", "speaker": "", "text": "038 · 徒花異譚 / Adabana Odd Tales"})
    records.append({"kind": "text", "speaker": "", "text":
                    "官方简体中文剧本，取自 data.arc 的 39 个 StringMap（UTF-16LE）。"
                    "引擎为 GSIWin（Silky's Plus 系），详情见文末说明。"})
    if names:
        roster = [clean(s) for s in names["strings"] if clean(s)]
        records.append({"kind": "section", "speaker": "", "text": "登场人物与用语"})
        for i in range(0, len(roster), 8):
            records.append({"kind": "text", "speaker": "",
                            "text": "、".join(roster[i:i + 8])})

    current_vol = None
    used_chars = 0
    for seq, m in enumerate(story, 1):
        vol = VOLUMES.get(m["name"][2] if len(m["name"]) > 2 else "", None)
        if vol != current_vol:
            current_vol = vol
            records.append({"kind": "part", "speaker": "", "text": vol or "本篇"})
        # one heading per scene file: six of the scenes open with the same
        # "──那是一种似曾相识的感觉" and are branch variants of one another, so
        # keep them visible as separate scenes instead of silently merging them.
        records.append({"kind": "section", "speaker": "",
                        "text": "场景 %d（StringMap #%d，%d 行）"
                                % (seq, m["index"], len(m["strings"]))})
        lines = [clean(s) for s in m["strings"]]
        lines = [s for s in lines if s]
        used_chars += sum(len(s) for s in lines)
        for line in lines:
            records.append({"kind": kind_of(line), "speaker": "", "text": line})
        records.append({"kind": "pagebreak", "speaker": "", "text": ""})

    return dict(records=records, story=story, maps=maps, counts=counts,
                names=names, used_chars=used_chars)


if __name__ == "__main__":
    out = main()
    records = out["records"]
    body = [r for r in records if r["kind"] in ("speech", "narration", "text")]
    chars = sum(len(r["text"]) for r in body)
    print("StringMap languages:", out["counts"])
    print("story maps:", len(out["story"]),
          "records:", len(records), "body:", len(body), "chars:", chars)
    write_book(
        root=ROOT,
        records=records,
        file="data.arc",
        codec="utf-16le",
        engine="gsiwin-silkys-plus (arc + lzss + stringmap)",
        note=("官方简体中文。data.arc 是 .arc 容器：u32 索引字节数 + 记录"
              "(u8 namelen, name, u32 size, u32 decsize, u32 offset，全部大端) + payload；"
              "每条 payload 是 Okumura LZSS(N=4096,F=18)，解压长度 == decsize。"
              "正文在 StringMap 表（u32 count + count×(u32 key,u32 offset) + UTF-16LE 串池），"
              "同一场景有简中/繁中/英/日四份，取简中 39 个场景、按索引序=阅读序；"
              "script.arc 的 52 个 .MES 只有逻辑（0 个 0x0A Msg），无正文。"
              "说话人：StringMap 不存每行说话人（名字另在 C7D 名表里），故引号台词按 speech 输出但 speaker 留空，"
              "不猜；行内 \\n/\\i 转义已清除。"),
    )
