#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""080-Kira Kira -> book.  Entry point: `python extract_arc_bgi.py --build`.

Pipeline: `.arc` (BGI PackFile) -> DSC decrypt+Huffman (`engine_arc_dsc`) ->
string-table references (`engine_arc_bgi_text`) -> records -> `emit.write_book`.

Speaker attribution is structural, not guessed: this build emits a bare name
string immediately before the line that name speaks, so a short punctuation-free
string followed by a `「...」` line is a speaker.  Strings that are asset ids
(`鹿実家_居間`, `bgm_150`, `アイ_春`) are dropped -- they are stage directions for
the engine, not prose.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import engine_arc_dsc as D  # noqa: E402
import engine_arc_bgi_text as T  # noqa: E402
from engine_arc_bgi import read_bgi  # noqa: E402
from emit import write_book  # noqa: E402

ROOT = "080-Kira Kira"
GAME = Path(r"F:\Galgame\_extract") / ROOT / "KIRA☆KIRA 煌煌舞台"

# asset / label identifiers: ascii+underscore+kana, no sentence punctuation
LABEL = re.compile(r"^[A-Za-z0-9_\u3040-\u30ff\u4e00-\u9fff]{2,16}$")
PUNCT = re.compile(r"[、。！？…‥「」『』（）\u3000]")
HAN_CHAR = re.compile(r"^[\u4e00-\u9fff]$")
QUOTE_START = re.compile(r"^[\u300c\u300e\uff08(]")
# leading full-width indent marks narration in this engine
NARRATION = re.compile(r"^[\u3000\s]+")


def is_label(s: str) -> bool:
    """Asset id rather than prose.

    Every stage direction in this build carries an underscore
    (`鹿実家_居間`, `アイ_春`, `き_冬制_不3_m`, `bgm_150`, `カット_051`), which is
    what separates them from a character name (`千絵`, `きらり`).
    """
    t = s.strip()
    if not t:
        return True
    if "_" in t and not PUNCT.search(t):
        return True
    if T.JUNK.match(t):
        return True
    if not re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", t):
        return True
    return False


def clean(s: str) -> str:
    return s.replace("\u3000", " ").strip()


def build(arc: Path) -> list[dict]:
    tab = read_bgi(arc)
    names = sorted(tab, key=lambda n: (int(n) if n.isdigit() else 0, n))
    records: list[dict] = []
    prev_group = None
    for name in names:
        try:
            d = D.decompress(tab[name])
        except D.DscError:
            continue
        tbl = T.table_offset(d)
        if not tbl:
            continue
        strings = T.split_table(d, tbl)
        lines = T.references(d, tbl, strings)
        group = (int(name) // 1000) if name.isdigit() else 0
        if group != prev_group:
            records.append({"kind": "part", "speaker": "",
                            "text": f"场景组 {group}"})
            prev_group = group
        i = 0
        # Drop engine asset ids first: the engine emits sprite/voice ids between
        # a speaker name and the line it speaks, so pairing on the raw list
        # loses ~97% of the names.
        prose = [s for s in lines if not is_label(s.strip())]
        while i < len(prose):
            cur = prose[i].strip()
            nxt = prose[i + 1].strip() if i + 1 < len(prose) else ""
            # Names here are pushed right before the line they speak, and one
            # character is enough: `舞`, `智`, `真` all occur (`len >= 2` was
            # dropping every single-character name).
            bare = (1 <= len(cur) <= 12 and not PUNCT.search(cur)
                    and not (len(cur) == 1 and not HAN_CHAR.match(cur)))
            if bare and QUOTE_START.match(nxt):
                records.append({"kind": "speech", "speaker": clean(cur),
                                "text": clean(nxt)})
                i += 2
                continue
            if bare:
                # a name or label we cannot attach to a line: emitting it bare
                # would put stray `千絵` lines in the book, so drop it.
                i += 1
                continue
            kind = "speech" if QUOTE_START.match(cur) else "narration"
            records.append({"kind": kind, "speaker": "", "text": clean(cur)})
            i += 1
    return records


def main() -> None:
    arc = GAME / "data01000.arc"
    recs = build(arc)
    body = [r for r in recs if r["kind"] in ("speech", "narration", "text")]
    print(f"records={len(recs)} body={len(body)} "
          f"speech={sum(1 for r in body if r['kind'] == 'speech')}")
    write_book(
        root=ROOT,
        records=recs,
        file="data01000.arc",
        codec="cp932",
        engine="bgi-ethornell",
        note=("BGI PackFile -> DSC (decrypt + Huffman) -> 字符串引用序。说话人取自"
              "名字串紧邻台词的引擎惯例；资源标识串（背景/曲名）已丢弃。"
              "本作有简体中文补丁（KIRA.chs），但其容器被改写，本轮未解，故为日文生肉。"),
    )


if __name__ == "__main__":
    main()
