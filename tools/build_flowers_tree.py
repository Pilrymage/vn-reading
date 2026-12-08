#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""034-Flowers (FLOWERS 秋篇, IGA): flat record -> chapter tree.

The shipped record is two `part` records deep ("第03章", "start.s") and has no
sections, so the reader gets one 316k-char slab.  This rebuilds the structure
from the container itself:

    script.iga entry order   00001, 01000, 01100 ... 08000
    the 5-digit prefix        0Nxxx = chapter N block, xxx = scene inside it
    opcode 0x043F / 0x0400    the text blocks themselves (`3F 04 00 <len>` +
                              Shift-JIS), scanned per entry with
                              engine_iga_script.scan_script

Chapter names come from the publisher's own chapter list (an external guide,
used only as a label source; the mapping to script blocks is internal):

    プロローグ / CHAPTER:1 ドロシーの旅立ち / CHAPTER:2 知恵を望むかかし /
    CHAPTER:3 心のないブリキのきこり / CHAPTER:4 臆病ライオン /
    CHAPTER:5 エメラルドの街の主 / CHAPTER:6 銀の靴

Block 01..06 each open with the Oz retelling (`オズの魔法使いという童話がある`),
which is the engine's own chapter header, so the 1000-digit split is not a guess.
06xxx runs past the chapter-6 body into the endings (06500/06510 ネリネとの
決別, 06600/06700 TRUE END), and 07xxx/08xxx are the remaining ending / EXTRA
blocks; they are kept in archive order and labelled by script name, not by an
ending name, because which flag selects which ending is not in this archive.

Text rules are copied verbatim from `extract_flowers.py` (＃ name fragment =
speaker for the next block), and the result is asserted to be *identical* to the
shipped record's text sequence, so the 316,055 characters cannot drift.

Output: data/nitro_records/034-Flowers-tree.json   (new file; original untouched)
Usage:  python build_flowers_tree.py [--dry]
"""
from __future__ import annotations

import io
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from emit import TEXT_KINDS, stats, write_book  # noqa: E402
from engine_iga import IgaArchive  # noqa: E402
from engine_iga_script import scan_script  # noqa: E402

IGA = Path(r"F:\Galgame\_extract\034-Flowers\FLOWERS 秋篇\script.iga")
HERE = Path(__file__).resolve().parent.parent
RECORDS = HERE / "data" / "nitro_records"
ROOT = "034-Flowers"
NEW_ROOT = f"{ROOT}-tree"
OLD_CHARS = 316055
OLD_RECORDS = 11370
NAME_MARK = "＃"
SCENE = re.compile(r"^03([a-z])_(\d{2})(\d{3})\.s$")

# part title -> 1000-blocks it owns. Labels are the publisher's chapter names.
PARTS = [
    ("序章（プロローグ）", ["00"]),
    ("第1章　ドロシーの旅立ち", ["01"]),
    ("第2章　知恵を望むかかし", ["02"]),
    ("第3章　心のないブリキのきこり", ["03"]),
    ("第4章　臆病ライオン", ["04"]),
    ("第5章　エメラルドの街の主", ["05"]),
    ("第6章　銀の靴", ["06"]),
    ("終章　エンディング／EXTRA（07xx–08xx）", ["07", "08"]),
]


def entry_records(texts: list[str]) -> list[dict]:
    """Same rules as extract_flowers.build(), one archive entry at a time."""
    out: list[dict] = []
    pending = ""
    for t in texts:
        t = t.strip()
        if not t:
            continue
        if t.startswith(NAME_MARK):
            nm = t[len(NAME_MARK):].strip()
            if nm and len(nm) <= 16:
                pending = nm
            continue
        if pending:
            out.append({"kind": "speech", "speaker": pending, "text": t})
            pending = ""
            continue
        kind = "speech" if t.startswith("「") else "narration"
        out.append({"kind": kind, "speaker": "", "text": t})
    return out


def block_of(name: str) -> str | None:
    m = SCENE.match(name)
    return m.group(2) if m else None


def build() -> tuple[list[dict], list[dict]]:
    arc = IgaArchive(IGA)
    scenes = []
    for e in arc.entries:
        name = e["name"]
        raw = bytes(c ^ 0xFF for c in arc.read(e))
        texts = scan_script(raw)
        recs = entry_records(texts)
        scenes.append({"name": name, "raw": len(raw), "fragments": len(texts),
                       "records": recs, "block": block_of(name),
                       "chars": sum(len(r["text"]) for r in recs)})
    return scenes, []


def assemble(scenes: list[dict]) -> tuple[list[dict], list[dict]]:
    records: list[dict] = []
    report: list[dict] = []
    for title, blocks in PARTS:
        group = [s for s in scenes if s["block"] in blocks]
        if not group:
            continue
        records.append({"kind": "part", "speaker": "", "text": title})
        chars = recs = scenes_n = 0
        first = True
        for s in group:
            if not s["records"]:
                continue
            records.append({"kind": "section", "speaker": "",
                            "text": f"▸ {s['name']}"})
            if not first:
                records.append({"kind": "pagebreak", "speaker": "", "text": ""})
            records.extend(s["records"])
            first = False
            scenes_n += 1
            recs += len(s["records"])
            chars += s["chars"]
        records.append({"kind": "pagebreak", "speaker": "", "text": ""})
        report.append({"part": title, "blocks": blocks, "scenes": scenes_n,
                       "records": recs, "chars": chars})
    return records, report


def verify(new: list[dict]) -> dict:
    old = json.loads((RECORDS / f"{ROOT}.json").read_text(encoding="utf-8"))
    old_txt = [(r["kind"], r.get("speaker", ""), r["text"])
               for r in old["records"] if r["kind"] in TEXT_KINDS]
    new_txt = [(r["kind"], r.get("speaker", ""), r["text"])
               for r in new if r["kind"] in TEXT_KINDS]
    assert old_txt == new_txt, "text sequence differs"
    old_chars = sum(len(t[2]) for t in old_txt)
    new_chars = sum(len(t[2]) for t in new_txt)
    assert old_chars == new_chars == OLD_CHARS, (old_chars, new_chars)
    assert len(new_txt) == OLD_RECORDS, len(new_txt)
    return {
        "old_records": len(old_txt), "new_records": len(new_txt),
        "old_chars": old_chars, "new_chars": new_chars,
        "chars_delta": new_chars - old_chars,
        "sequence_identical": old_txt == new_txt,
        "old_parts": sum(1 for r in old["records"] if r["kind"] == "part"),
        "old_sections": sum(1 for r in old["records"] if r["kind"] == "section"),
        "new_parts": sum(1 for r in new if r["kind"] == "part"),
        "new_sections": sum(1 for r in new if r["kind"] == "section"),
        "new_pagebreaks": sum(1 for r in new if r["kind"] == "pagebreak"),
        "old_stats": old["stats"], "new_stats": stats(new),
        "heading_chars": sum(len(r["text"]) for r in new
                             if r["kind"] in ("part", "section")),
        "old_heading_chars": sum(len(r["text"]) for r in old["records"]
                                 if r["kind"] in ("part", "section")),
    }


def main(argv: list[str]) -> int:
    scenes, _ = build()
    records, report = assemble(scenes)
    checks = verify(records)
    for p in report:
        print(f"  {p['part']:<28} {p['scenes']:>2}場 {p['records']:>5}段 {p['chars']:>6}字")
    print("scene inventory:")
    for s in scenes:
        print(f"   {s['name']:<16} raw={s['raw']:7d} frag={s['fragments']:5d} "
              f"rec={len(s['records']):5d} chars={s['chars']:6d}")
    print("checks:", json.dumps({k: v for k, v in checks.items()
                                 if k not in ("old_stats", "new_stats")},
                                ensure_ascii=False))

    if "--dry" in argv:
        return 0

    note = (
        "结构重排（tree 版，原记录 034-Flowers.json 未改动）：按 script.iga 的条目顺序"
        "与条目名里的 5 位场景号分章——0Nxxx 的 N 为章块（01000→第1章 … 06000→第6章），"
        "章名取自官方章节表（プロローグ／ドロシーの旅立ち／知恵を望むかかし／"
        "心のないブリキのきこり／臆病ライオン／エメラルドの街の主／銀の靴）；"
        "每个已解密的 .s 内用 opcode 0x043F/0x0400 的 Shift-JIS 文本块取正文，"
        "＃开头片段作说话人（与 extract_flowers.py 完全同一规则）。"
        "章块 01-06 的首个场景都以『オズの魔法使いという童話がある』开场，是引擎自带的章头，"
        "故 1000 位分章不是推测。06xxx 越过第6章本编进入结局块"
        "（06500/06510 ネリネとの決別、06600/06700 TRUE END），07xxx/08xxx 为其余结局与"
        "苏芳视角块，均保持归档顺序、按脚本名标注而不臆断结局名。"
        "全文段数 11370、字数 316055 与原记录逐条一致（顺序也完全相同）。"
        "汉化版内嵌在 FLOWERS_CHS.exe 内且二次加密，故仍为日文原文（生肉）。"
    )
    out = write_book(root=NEW_ROOT, records=records,
                     file="FLOWERS 秋篇/script.iga", codec="cp932", engine="iga",
                     tag="生肉", note=note)
    print("wrote:", out)
    return 0


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    raise SystemExit(main(sys.argv))
