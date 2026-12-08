#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Extract 428 Shibuya Scramble script from `script/to.sns64`.

The container chain, each step verified against real bytes:

    AGAR WAD                     -> stream/entry table, payload at data_offset+offset
    sns payload                  -> subtract the fixed 16-byte key `CSD-CSCNV:01.82\\0`
    SnsHeader                    -> 94 embedded entries, each `{i32 off, i32 size}`
    per-entry                    -> 0x30 name, then a run of UTF-8 scene text

The scene text is not valid XML despite the `.xml` names: the payload is a
compiled tree whose *string pool* is the prose. Runs of kana/kanji long enough
to be dialogue are therefore harvested by scanning, and each run is trimmed of
the engine's truncated XML escapes (`仝` is a mangled `\u`), which survive as
lone characters at run boundaries.

Language note: this archive is Japanese only. `localization/game/en.json` holds
1,161 Chinese UI strings, but the script itself has no Chinese edition in this
installation — the two `script/to.sns64` entries are byte-identical.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
sys.path.insert(0, str(Path(__file__).resolve().parent))
import emit  # noqa: E402
import engine_428_wad as W  # noqa: E402
import engine_428_sns as S  # noqa: E402

# A prose run: at least 6 chars from the Japanese/Chinese/ASCII text ranges.
RUN = re.compile(
    r"[\u3000-\u9fff\u3040-\u30ff\uff00-\uffef"
    r"A-Za-z0-9、。！？…‥「」『』（）ー～―・：；,\s]{6,}"
)
HAS_WORD = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff]")
# `仝` appears where a `\uXXXX` escape was cut in half by the string pool.
BROKEN = "仝"


def clean(text: str) -> str:
    text = text.replace(BROKEN, "")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def split_speaker(text: str) -> tuple[str, str]:
    """Return ("", text): 428 carries speakers in a separate scene field.

    The prose pool stores dialogue without a name attached — the name lives in
    the scene node, not the string. A `^名「…」` heuristic therefore produces
    false positives on ordinary Japanese narration (`月刊「…」`, `猫喫茶「…」`),
    which is worse than no attribution at all, so nothing is guessed here.
    """
    return "", text


def extract(wad: Path = W.NEW) -> list[dict]:
    files, data_offset = W.read_wad(wad)
    ent = next(f for f in files if f["name"] == "script/to.sns64")
    payload = bytes(W.sns_decode(bytearray(W.read_file(wad, data_offset, ent))))
    h = S.read_sns(payload)

    records: list[dict] = []
    seen: set[str] = set()
    for idx, f in enumerate(h["files"]):
        blob = payload[f["off"] : f["off"] + f["size"]]
        name = blob[:0x30].split(b"\x00", 1)[0].decode("ascii", "replace")
        if not name.endswith(".xml"):
            continue
        text = blob.decode("utf-8", "ignore")
        scene = name.rsplit(".", 1)[0]
        records.append({"kind": "section", "speaker": "", "text": scene})
        for m in RUN.finditer(text):
            body = clean(m.group())
            if not body or len(HAS_WORD.findall(body)) < 3:
                continue
            if body in seen:
                continue
            seen.add(body)
            speaker, line = split_speaker(body)
            kind = "speech" if speaker else "narration"
            records.append({"kind": kind, "speaker": speaker, "text": line})
    return records


def main() -> int:
    recs = extract()
    if not recs:
        print("no records")
        return 1
    emit.write_book(
        root="050-428 Shibuya Scramble",
        records=recs,
        file="shibuya_desktop_data_core.wad!script/to.sns64",
        codec="utf-8",
        engine="chunsoft-agar+sns",
        note=(
            "AGAR WAD + sns 固定 16 字节密钥。剧本仅日文版：兩份 script/to.sns64 "
            "字节相同，localization/game/en.json 的 1161 条中文只是 UI。"
        ),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
