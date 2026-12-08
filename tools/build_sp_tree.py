#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""091-Summer Pockets -- rebuild the flat chapter dump as the game's real tree.

Evidence (all from the install, none invented)
---------------------------------------------
`SceneZH.pck` keeps its scene **name table** in clear (the dialogue body was
moved to `dat/*.dbs`, so the pack holds logic only -- verified: the decompressed
string pool of every scene contains speaker names and resource names, no prose).
That name table *is* the scenario map, and it matches the dbs file numbering one
for one:

    10_プロローグ0725 … 10_日常0807   序章（7/25–8/7 的序章＋日常）
    20_しろは0729am … 0821          白羽
    30_蒼…                          蒼
    40_鴎…                          鴎
    50_紬…                          紬
    60_うみ0725 … 0829              ALKA（羽未／海的轮回之夏）
    70_終章_0001 … 9999             Pockets 终章
    80_幻想パート／神社／秘密基地／駄菓子屋   番外（地图支线）
    90_島キング／卓球／称号定義／namae_all     附录（小游戏与资料表）

So the extractor's eight chapter groups already sit on the right boundaries --
what is wrong is the *labelling*: `60_umi` is not a generic "海线" but ALKA, and
`70_Epilogue` is the Pockets finale; `80_etc` is not 番外 in the sense of a bonus
story but the map-selectable daily side scenes.

What cannot be recovered (and is therefore not faked)
-----------------------------------------------------
A `section` boundary needs the dbs row where a scene starts.  It is not
derivable: the scene bytecode has no TEXT opcode left and no dbs row id (probe:
pushed integers are property ids such as 84/12/26/1001, not a dense id range),
`read_flag_cnt` over-counts against the row counts per group (e.g. ALKA 16,277 vs
11,956 rows) because one text id is shared by branch variants, and only 5 scenes
still carry a `___sp_text_<id>` image name.  Sections therefore carry the scene
inventory (dates, counts) -- a real index of the route -- instead of pretending
to cut the body at an unproven offset.

Body records are copied verbatim; only `part`/`section` records are emitted.
"""
from __future__ import annotations

import collections
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import emit  # noqa: E402
from emit import stats, write_book  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
OLD = DATA / "nitro_records" / "091-Summer Pockets.json"
NEW_ROOT = "091-Summer Pockets-tree"
PCK = Path(r"F:\Galgame\_extract\091-Summer Pockets\Summer Pockets\SceneZH.pck")

BODY = {"speech", "narration", "text", "choice"}

# old part title -> (scene-name prefix, real part title)
PARTS: list[tuple[str, str, str]] = [
    ("序章", "10", "第一部　序章（七月二十五日～八月七日）"),
    ("白羽线", "20", "第二部　白羽（鳴瀬しろは）"),
    ("苍线", "30", "第三部　蒼（空門蒼）"),
    ("鸥线", "40", "第四部　鴎（久島鴎）"),
    ("䌷线", "50", "第五部　紬（紬ヴェンダース）"),
    ("海线", "60", "第六部　ALKA（海／羽未　轮回之夏）"),
    ("终章", "70", "第七部　Pockets　终章"),
    ("番外篇", "80", "第八部　番外（地图支线：幻想パート・神社・秘密基地・粗点心店）"),
]


def scene_names() -> list[str]:
    """The pack's scene name table, read without decompressing any scene."""
    import engine_siglus as S

    pk = S.open_pack(PCK)
    return list(pk.scene_names)


def inventory(names: list[str], prefix: str) -> str:
    """One compact line: which scene families (and which dates) a part covers.

    A scene name is `<prefix>_<family><MMDD|NNNN>[_u7|_u9]`: `20_しろは0729pm`
    is the 7/29 evening of 白羽's route, `80_神社0001` is shrine scene 1, and the
    `_u7`/`_u9` suffixes are the replays with 羽未 present (羽未 = 海).  Dates are
    the four-digit `0[7-9]MM` values; everything else is a scene counter.
    """
    mine = [n for n in names if n.startswith(prefix + "_")]
    if not mine:
        return ""
    base = [n for n in mine if not re.search(r"_u[79]$", n)]
    var = [n for n in mine if re.search(r"_u[79]$", n)]
    fams: dict[str, list[tuple[str, bool]]] = {}
    for n in base:
        stem = n[len(prefix) + 1:]
        m = re.search(r"(\d{3,4})(?:am|pm)?$", stem)
        if not m:
            fams.setdefault(stem.rstrip("_") or stem, []).append(("", False))
            continue
        num = m.group(1)
        is_date = len(num) == 4 and num[1:2] == "0" and num[0] in "789"
        fams.setdefault(stem[:m.start()].rstrip("_") or stem, []).append((num, is_date))
    bits = []
    for fam, items in fams.items():
        dated = any(d for _n, d in items)
        nums = sorted({int(n) for n, _d in items if n})
        if not nums:
            bits.append(f"{fam} {len(items)} 幕")
            continue
        spans = []
        start = prev = nums[0]
        for v in nums[1:]:
            if v != prev + 1:
                spans.append((start, prev))
                start = v
            prev = v
        spans.append((start, prev))
        txt = "・".join(f"{a:04d}" if a == b else f"{a:04d}–{b:04d}"
                       for a, b in spans)
        label = " "
        bits.append(f"{fam}{label}{txt}（{len(items)} 幕）")
    tail = f"；另有 _u7/_u9 变体 {len(var)} 幕（羽未在场版本，共用正文）" if var else ""
    return f"▸ 幕表 {prefix}_：{'／'.join(bits)}{tail}"


def main() -> None:
    old = json.loads(OLD.read_text(encoding="utf-8"))
    recs = old["records"]
    before = stats([r for r in recs if r["kind"] in BODY])
    print(f"old: {len(recs)} records / {before['chars']:,} chars  "
          f"parts={sum(1 for r in recs if r['kind']=='part')}")

    # --- split the flat dump on its part records
    chunks: list[tuple[str, list[dict]]] = []
    cur_title = ""
    cur: list[dict] = []
    for r in recs:
        if r["kind"] == "part":
            chunks.append((cur_title, cur))
            cur_title, cur = r["text"], []
            continue
        if r["kind"] in BODY or r["kind"] == "pagebreak":
            cur.append(r)
    chunks.append((cur_title, cur))
    chunks = [c for c in chunks if c[1] or c[0]]
    print("chunks:", [(t, len(b)) for t, b in chunks])

    names = scene_names()
    print(f"scene name table: {len(names)} scenes")

    by_title = {t: b for t, b in chunks}
    out: list[dict] = []
    for old_title, prefix, new_title in PARTS:
        body = by_title.get(old_title)
        if body is None:
            raise SystemExit(f"missing chunk {old_title!r}")
        out.append({"kind": "part", "speaker": "", "text": new_title})
        inv = inventory(names, prefix)
        if inv:
            out.append({"kind": "section", "speaker": "", "text": inv})
        out.extend(body)
    # appendices keep their extracted blocks, re-titled to the pack's own names
    APPX = [("附录 A：岛民战斗", "附录 A　岛民战斗（島キング・岛可梦对战）"),
            ("附录 B：乒乓球", "附录 B　乒乓球（卓球ミニゲーム）"),
            ("附录 C：记录", "附录 C　记录（称号表）"),
            ("附录 D：人物名表", "附录 D　人物名表")]
    for old_title, new_title in APPX:
        body = by_title.get(old_title)
        if body is None:
            raise SystemExit(f"missing appendix {old_title!r}")
        out.append({"kind": "part", "speaker": "", "text": new_title})
        out.extend(body)

    # --- guards: nothing lost, nothing invented
    after = stats([r for r in out if r["kind"] in BODY])
    old_text = "".join(r["text"] for r in recs if r["kind"] in BODY)
    new_text = "".join(r["text"] for r in out if r["kind"] in BODY)
    print(f"new: {len(out)} records / {after['chars']:,} chars")
    print(f"char delta = {after['chars'] - before['chars']}  "
          f"text identical = {old_text == new_text}")
    print(f"structure records: {sum(1 for r in recs if r['kind'] in ('part','section'))}"
          f" -> {sum(1 for r in out if r['kind'] in ('part','section'))}")
    if after["chars"] != before["chars"] or old_text != new_text:
        raise SystemExit("body text changed -- refusing to write")

    write_book(
        root=NEW_ROOT, records=out, file=old["file"], codec=old["codec"],
        engine=old["engine"],
        note="结构版：正文与 `091-Summer Pockets.json` 逐字相同（按 part 切块后原序重排"
             "结构记录）。部级边界依据 `SceneZH.pck` 的场景名表：10_プロローグ／日常→序章、"
             "20_しろは→白羽、30_蒼→蒼、40_鴎→鴎、50_紬→紬、60_うみ→ALKA、70_終章→Pockets、"
             "80_幻想パート・神社・秘密基地・駄菓子屋→番外；90/99/namae_all→附录 A–D。"
             "section 只写幕表（日期与幕数），不写正文切点：场景包正文已被抽走，"
             "scene→dbs 行对应不可恢复（见 data/engine_trials/struct_sp.json）。",
    )


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
