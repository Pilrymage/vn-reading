#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Aoishiro HD (Unity / Agnes-style .as scripts) extractor.

The game ships plain UTF-8 ``.as`` scripts per language under
``StreamingAssets/SCRIPT/AS_<lang>/AS/<route>/<file>.as``; ``AS_zh_cn`` is the
official Simplified Chinese script, so no decoding is needed.

Script shape::

    //■おまけシナリオ「《剣》の巻」      <- file banner (comment)
    //■◇死者からの电话                   <- section title (comment)
    WIN_MES(){
    　念大学时同为剑道社伙伴的朋友中，有一个
    特别喜欢刀剑的人。
    }

    CHA_MES(8,0){
    　台词正文
    }

``WIN_MES`` is narration, ``CHA_MES(n, ...)`` is speech by character ``n``.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from emit import write_book  # noqa: E402

ROOT = "077-Aoishiro"
EXTRACT = Path(r"F:\Galgame\_extract\077-Aoishiro\AOISHIRO HD")
SCRIPT_DIR = EXTRACT / "AOISHIRO_HD_REMASTER_Data" / "StreamingAssets" / "SCRIPT"

ROUTE_NAMES = {
    "a1_yasumi": "A1 安栖", "a2_yasumi": "A2 安栖", "a3_yasumi": "A3 安栖",
    "a4_yasumi": "A4 安栖", "a5_yasumi": "A5 安栖",
    "b3_nami": "B3 浪", "b4_nami": "B4 浪", "b5_nami": "B5 浪",
    "c2_migiwa": "C2 汀", "c3_migiwa": "C3 汀", "c4_migiwa": "C4 汀", "c5_migiwa": "C5 汀",
    "d3_kaya": "D3 茅", "d4_kaya": "D4 茅", "d5_kaya": "D5 茅",
    "e3_kohaku": "E3 琥珀", "e4_kohaku": "E4 琥珀", "e5_kohaku": "E5 琥珀",
    "f4_ground": "F4 校庭", "f5_ground": "F5 校庭",
    "g_etc": "其他", "w_end": "结局", "z_seal_sce": "封印",
    "x_cpy": "复用", "x_org": "原始", "y_blank": "空",
}

# WIN_MES / WIN_MES_V / CHA_MES blocks; also the *_MES variants used here.
# WIN_MES_V(汀, -1, PAN_C, V02_0155){  <- first arg is the speaker's display name
MES_RE = re.compile(
    r"^(WIN_[A-Z_]*MES[A-Z_]*|CHA_[A-Z_]*MES[A-Z_]*|MES)\s*\(([^)]*)\)\s*\{$"
)
# first args that are not character names
NOT_NAMES = {"", "PAN_C", "-1", "0"}
NAME_OK = re.compile(r"^[\u4e00-\u9fff\u3040-\u30ffA-Za-z][\u4e00-\u9fff\u3040-\u30ffA-Za-z0-9・ーの\s]{0,15}$")
TITLE_RE = re.compile(r"^//■◇?(.+)$")
# a clean prose line: has CJK, no engine macro characters
JUNK = re.compile(r"[{}()<>#*@\\]|^\s*//")


def clean(text: str) -> str:
    text = text.replace("\u3000", " ").replace("\r", " ")
    text = re.sub(r"%[a-zA-Z0-9_]+", "", text)      # engine inline macros
    text = re.sub(r"\$[a-zA-Z0-9_]+", "", text)
    return text.strip()


def is_prose(line: str) -> bool:
    if not line or JUNK.search(line):
        return False
    han = sum(1 for c in line if "\u4e00" <= c <= "\u9fff")
    return han >= 1 and len(line.strip()) >= 2


def parse_file(path: Path) -> list[dict]:
    try:
        text = path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        text = path.read_bytes().decode("gb18030", "replace")
    recs: list[dict] = []
    depth = 0
    cur: dict | None = None   # {"kind","speaker","buf"}
    speakers: dict[str, str] = {}

    for raw in text.splitlines():
        line = raw.rstrip()
        stripped = line.strip()

        m = MES_RE.match(stripped)
        if m and depth == 0:
            head, args = m.group(1), m.group(2).strip()
            first = args.split(",")[0].strip() if args else ""
            if head.startswith("CHA_"):
                kind, speaker = "speech", first
            else:
                kind, speaker = "narration", ""
                if head.startswith("WIN_") and first not in NOT_NAMES and NAME_OK.match(first):
                    # WIN_MES_V(汀, ...) names the speaker explicitly
                    kind, speaker = "speech", first
            cur = {"kind": kind, "speaker": speaker, "buf": []}
            depth = 1
            continue

        if cur is not None:
            if stripped == "}":
                body = "\n".join(x for x in cur["buf"] if x)
                body = clean(body)
                if body and len(body) >= 2:
                    recs.append({"kind": cur["kind"], "speaker": cur["speaker"], "text": body})
                cur = None
                depth = 0
                continue
            if stripped.startswith("//"):
                continue
            if stripped == "{":
                depth += 1
                continue
            if stripped == "}":
                depth -= 1
                continue
            cand = clean(line)
            if cand and is_prose(cand):
                cur["buf"].append(cand)
            continue

        mt = TITLE_RE.match(stripped)
        if mt:
            title = mt.group(1).strip()
            if title and not re.fullmatch(r"[―—\-\s]+", title):
                recs.append({"kind": "section", "speaker": "", "text": title})

    return recs


def main() -> None:
    base = SCRIPT_DIR / "AS_zh_cn" / "AS"
    if not base.is_dir():
        raise SystemExit(f"missing {base}")
    records: list[dict] = []
    per_route: list[tuple[str, int]] = []
    for route in sorted(p for p in base.iterdir() if p.is_dir()):
        files = sorted(route.rglob("*.as"))
        n_before = len(records)
        records.append({"kind": "part", "speaker": "", "text": ROUTE_NAMES.get(route.name, route.name)})
        for f in files:
            records.append({"kind": "section", "speaker": "",
                            "text": f.stem.replace("_", " ")})
            records.extend(parse_file(f))
        per_route.append((route.name, len(records) - n_before))

    write_book(
        root=ROOT,
        records=records,
        file="StreamingAssets/SCRIPT/AS_zh_cn/AS/**/*.as",
        codec="utf-8",
        engine="unity-as",
        title="AOISHIRO HD",
        note="官方简体中文脚本目录 AS_zh_cn（.as 明文 UTF-8）；WIN_MES=旁白，CHA_MES=角色台词。",
    )
    for name, n in per_route:
        print(f"  {name:<14} {n:>6}")
    print(f"total {len(records)}")


if __name__ == "__main__":
    main()
