#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract ISLAND (025) from the Chinese patch archive `cnscene.int`.

`cnscene.int` (3.1 MB) holds 498 KIF entries; each entry is a Blowfish-encrypted
`CatScene` zlib blob.  The archive carries both the Japanese and the translated
copy of each scene, so every file is classified by kana density and only the
Chinese copies are emitted (the Japanese duplicates are dropped, not merged).

Usage: python extract_light_island.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from engine_misc_cs2_kif import Blowfish, MT19937CatSystem, cst_body, cst_strings, kif_entries  # noqa: E402
from emit import write_book  # noqa: E402

ARCHIVE = Path(r"F:\Galgame\_extract\025-Island\ISLAND\cnscene.int")
KANA = re.compile(r"[\u3040-\u30ff]")
HAN = re.compile(r"[\u4e00-\u9fff]")
CTRL = re.compile(r"[\x00-\x08\x0b-\x1f]")
RUBY = re.compile(r"\[([^\[\]/]+)/[^\[\]]*\]")  # [汉字/读音] -> 汉字
# cp932-as-GBK debris that never occurs in Chinese prose
MOJIBAKE = set("偺丠乧乽乿偭偰偙偺僩僐僢僔僙僯僼儔儕儞丂俤俶俢俢俢俢亀亁枹棃梊憐恾")


def scene_texts(body: bytes) -> tuple[list[tuple[str, bytes]], int, int]:
    """-> ([(speaker_raw, text_raw)], kana_in_cp932, han) for encoding vote."""
    out = []
    speaker = b""
    kana = han = 0
    for kind, raw in cst_strings(body):
        try:
            probe = raw.decode("cp932")
        except UnicodeDecodeError:
            probe = ""
        kana += sum(1 for c in probe if "\u3040" <= c <= "\u30ff")
        han += sum(1 for c in probe if "\u4e00" <= c <= "\u9fff")
        if kind == 0x21:
            speaker = raw
            continue
        out.append((speaker, raw))
        speaker = b""
    return out, kana, han


def build() -> tuple[list[dict], dict]:
    raw = ARCHIVE.read_bytes()
    entries = kif_entries(raw)
    seed = int.from_bytes(raw[8 + 0x44:8 + 0x48], "little")
    bf = Blowfish((MT19937CatSystem(seed).rand()).to_bytes(4, "little"))
    records: list[dict] = []
    stats = {"entries": len(entries), "scenes_cn": 0, "scenes_jp": 0, "lines": 0, "kana_lines": 0}
    scene_no = 0
    for name, off, size in entries:
        if off + size > len(raw) or size < 64:
            continue
        data = bf.dec_bytes(raw[off:off + size])
        body = cst_body(data)
        if not body:
            continue
        pairs, kana, han = scene_texts(body)
        if not pairs:
            continue
        # The archive stores each scene twice: the Japanese source and the
        # translated copy, sometimes inside one CST.  A string that decodes as
        # cp932 *with kana* is the Japanese copy and is skipped.
        stats["scenes_cn"] += 1
        scene_no += 1
        records.append({"kind": "part", "speaker": "", "text": "SCENE %03d" % scene_no})
        kept = 0
        for spk_raw, text_raw in pairs:
            try:
                if KANA.search(text_raw.decode("cp932")):
                    continue
            except UnicodeDecodeError:
                pass
            spk = CTRL.sub("", spk_raw.decode("gbk", "ignore")).strip("\u3000 ")
            text = CTRL.sub("", text_raw.decode("gbk", "ignore"))
            text = text.replace("\\n", "\n").replace("\\r", "")
            text = RUBY.sub(r"\1", text)
            text = re.sub(r"\\[A-Za-z@][0-9A-Za-z]*;?", "", text)
            for line in text.split("\n"):
                line = line.strip("\u3000 ")
                if not line or any(c in MOJIBAKE for c in line):
                    continue
                if KANA.search(line):
                    stats["kana_lines"] += 1
                if spk:
                    records.append({"kind": "speech", "speaker": spk, "text": line})
                else:
                    records.append({"kind": "narration", "speaker": "", "text": line})
                stats["lines"] += 1
                kept += 1
        if not kept:
            records.pop()
            scene_no -= 1
    return records, stats


def main() -> int:
    records, stats = build()
    print(stats)
    out = write_book(
        root="025-Island",
        records=records,
        file=r"ISLAND\cnscene.int (KIF -> CatScene zlib, Frontwing Blowfish)",
        codec="gbk",
        engine="catsystem2-kif",
        note="使用汉化补丁的 cnscene.int（中文）；包内日文副本按假名密度自动剔除。",
    )
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
