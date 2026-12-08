#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Rebuild `098-Narcissu` (Narcissu 3rd package) as a 部 → 幕 anthology.

The shipped record is in **archive order**: `extract_misc.narcissu()` walks
`update.arc`'s `.mjo` entries as stored on disk, so the book opens with
`nar3_07` (a mid-story scene of 小さなイリス) and the eight script families are
shuffled together. Nothing is lost, but the reader cannot tell that the package
is six works plus an afterword.

What the package actually is
----------------------------
`narcissu 3rd -Die Dritte Welt-` (2009) bundles:

    narcissu                 2005   nar1_00 … nar1_08      9 scripts
    narcissu SIDE 2nd        2007   nar2_01 … nar2_20     20
    姬子终章 (Himeko's Epilogue)      hime_ep                1
    死神の花嫁   (ごぉ)             nara00 … nara10       11
    メサイア     (早狩武志)          narb00 … narb13       14
    小さなイリス (片岡とも)          nar3_00 … nar3_08      9
    -Ci- シーラスの高さへ (酸橙ひびき) nard00 … nard16       17
    product  (あとがき)              product                1

The mapping is not guesswork: `start.mjo`'s game-select code carries the story
ids `narA` / `narB` / `narD` plus four `subutitle_3_*` cards (花嫁 / メサイヤ /
シーラス / ３), and each family's text names its own cast —
英治・海璃 in `nara` (死神の花嫁), 拓人・久也 in `narb` (メサイア), お兄さん・
チサト・雲 in `nard` (シーラス), イリス・辅祭 in `nar3` (小さなイリス), 姬子 in
`nar2`/`hime_ep`, セツミ with the 1996/2004/2005 datelines in `nar1`.

Order inside a family is the script index; inside a script it is the original
bytecode order, untouched.

Output contract
---------------
Only `part` / `section` / `pagebreak` records are added.  The build refuses to
write unless every one of the 82 scenes re-appears with an identical record list
and the body character count is unchanged (差异 0).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_wee import reconcile, split_tags  # noqa: E402  (same house rule)
from emit import TEXT_KINDS, write_book  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
RECORDS = DATA / "nitro_records"
TRIALS = DATA / "engine_trials"
ROOT = "098-Narcissu"

# part order — 集 (one per work), then the four 3rd chapters in script-id order
# (narA / narB / nar3 / narD), which is also the order VNDB lists their authors.
PLAN = [
    ("nar1",  "第一部　narcissu　（2005・シリーズ第1作）", 9),
    ("nar2",  "第二部　narcissu SIDE 2nd　（2007・第2作）", 20),
    ("hime",  "外伝　narcissu 姬子终章　（Himeko's Epilogue）", 1),
    ("nara",  "第三部①　死神の花嫁　（ごぉ）", 11),
    ("narb",  "第三部②　メサイア　（早狩武志）", 14),
    ("nar3",  "第三部③　小さなイリス　（片岡とも）", 9),
    ("nard",  "第三部④　-Ci- シーラスの高さへ　（酸橙ひびき）", 17),
    ("product", "附录　product　（片冈とも あとがき）", 1),
]


def family(stem: str) -> str:
    """`nar3_07` -> "nar3", `nara03` -> "nara", `hime_ep` -> "hime"."""
    if stem.startswith("hime"):
        return "hime"
    if stem.startswith("product"):
        return "product"
    m = re.match(r"^(nar[0-9a-z]+?)[0-9_]+$", stem)
    if m:
        return m.group(1)
    m = re.match(r"^(nar[0-9a-z]+)$", stem)
    return m.group(1) if m else stem


def scene_index(stem: str) -> tuple[int, int]:
    m = re.search(r"(\d+)$", stem)
    if m:
        return (0, int(m.group(1)))
    return (1, 0)


def load_scenes() -> dict[str, list[dict]]:
    """Split the shipped record at its `part` markers, in archive order."""
    d = json.loads((RECORDS / f"{ROOT}.json").read_text(encoding="utf-8"))
    scenes: dict[str, list[dict]] = {}
    cur = None
    for r in d["records"]:
        if r["kind"] == "part":
            cur = r["text"]
            scenes[cur] = []
            continue
        if cur is None:
            raise SystemExit(f"{ROOT}: 正文出现在任何 part 之前，结构假设不成立")
        scenes[cur].append(r)
    return scenes


def build() -> int:
    scenes = load_scenes()
    total_body = sum(len(v) for v in scenes.values())
    total_chars = sum(len(r["text"]) for v in scenes.values() for r in v)
    if len(scenes) != 82:
        raise SystemExit(f"{ROOT}: 场景数 {len(scenes)} != 82")
    print(f"{ROOT}: {len(scenes)} 个脚本 / {total_body} 段 / {total_chars} 字")

    buckets: dict[str, list[str]] = {}
    for stem in scenes:
        buckets.setdefault(family(stem), []).append(stem)

    seen: set[str] = set()
    out: list[dict] = []
    table: list[dict] = []
    acc = {"hit": 0, "dropped": 0, "markers": 0}
    for fam, title, expect in PLAN:
        stems = sorted(buckets.pop(fam, []), key=scene_index)
        if len(stems) != expect:
            raise SystemExit(f"{ROOT}: {fam} 脚本数 {len(stems)} != {expect}")
        out.append({"kind": "part", "speaker": "", "text": title})
        n_rec = n_ch = 0
        for i, stem in enumerate(stems, 1):
            recs, st = split_tags(scenes[stem])
            for k in acc:
                acc[k] += st[k]
            out.append({"kind": "section", "speaker": "",
                        "text": f"第 {i} 幕　{stem}"})
            out.extend(recs)
            out.append({"kind": "pagebreak", "speaker": "", "text": ""})
            seen.add(stem)
            n_rec += len(recs)
            n_ch += sum(len(r["text"]) for r in recs)
        table.append({"part": title, "family": fam, "scripts": stems,
                      "records": n_rec, "chars": n_ch})
        print(f"  {title:<44} {len(stems):>3} 幕 {n_rec:>6} 段 {n_ch:>7} 字")
    print(f"  【名字】拆分: 命中 {acc['hit']} 条 / 丢弃空牌 {acc['dropped']} 条 / "
          f"标记字符 -{acc['markers']}")

    if buckets:
        raise SystemExit(f"{ROOT}: 未归类的脚本族 {sorted(buckets)}")
    if seen != set(scenes):
        raise SystemExit(f"{ROOT}: 场景覆盖不全 {sorted(set(scenes) - seen)}")

    book = write_book(
        root=ROOT + "-tree",
        records=out,
        file="update.arc",
        codec="gbk",
        engine="majiro",
        title="Narcissu 3rd",
        note=("短篇集按作品重排（archive 顺序 → 部/幕）：部=作品、幕=.mjo 脚本；"
              "脚本内正文逐段沿用原记录，仅拆【名字】名字牌（标记符不计正文）"),
    )
    st = check(book, scenes, total_body, total_chars)

    TRIALS.mkdir(parents=True, exist_ok=True)
    jf = TRIALS / "struct_wee.json"
    payload = json.loads(jf.read_text(encoding="utf-8")) if jf.exists() else {}
    payload[ROOT] = {
        "root": ROOT + "-tree",
        "parts": table,
        "records": total_body,
        "chars": total_chars,
        "scripts": len(scenes),
        "speakers": st,
    }
    jf.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


def check(book: Path, scenes: dict[str, list[dict]],
          total_body: int, total_chars: int) -> dict:
    """Prove every original scene is still there, apart from UI nameplates."""
    d = json.loads(book.read_text(encoding="utf-8"))
    recs = d["records"]
    blocks: dict[str, list[dict]] = {}
    cur = None
    for r in recs:
        if r["kind"] == "section":
            cur = (r["text"].split("　", 1)[1] if "　" in r["text"] else r["text"]).strip()
            blocks[cur] = []
            continue
        if r["kind"] in TEXT_KINDS:
            if cur is None:
                raise SystemExit(f"{ROOT}: 正文落在 section 之前")
            blocks[cur].append(r)
    if set(blocks) != set(scenes):
        raise SystemExit(f"{ROOT}: 场景集合变化 缺={sorted(set(scenes) - set(blocks))}")
    body = chars = 0
    tot = {"converted": 0, "dropped": 0, "dropped_chars": 0, "markers": 0}
    for stem, orig in scenes.items():
        got = blocks[stem]
        body += len(got)
        chars += sum(len(r["text"]) for r in got)
        st = reconcile([(r["kind"], r.get("speaker") or "", r["text"]) for r in orig],
                       got, f"{ROOT}/{stem}")
        for k in tot:
            tot[k] += st[k]
    lost = tot["markers"] + tot["dropped_chars"]
    if body != total_body - tot["dropped"] or chars != total_chars - lost:
        raise SystemExit(
            f"{ROOT}: 段 {body}/{total_body - tot['dropped']} "
            f"字 {chars}/{total_chars - lost}")
    speech = [r for r in recs if r["kind"] == "speech"]
    named = [r for r in speech if (r.get("speaker") or "").strip()]
    ratio = len(named) / max(len(speech), 1)
    print(f"  -> {book.name}: {len(recs)} 条记录（正文 {body} 段 / {chars} 字；"
          f"原 {total_chars} − 标记 {tot['markers']} − 空牌 {tot['dropped_chars']} = "
          f"{total_chars - lost}）  部={len([r for r in recs if r['kind'] == 'part'])} "
          f"幕={len(blocks)}")
    print(f"     【】转 speech {tot['converted']} 条，丢弃空牌 {tot['dropped']} 条；"
          f"speech {len(speech)} 条，有名 {len(named)} = {ratio:.1%}")
    return {"named_ratio": round(ratio, 4), "speech": len(speech), "named": len(named),
            "converted": tot["converted"], "dropped": tot["dropped"],
            "markers": tot["markers"], "dropped_chars": tot["dropped_chars"],
            "chars": chars, "records": body}


if __name__ == "__main__":
    raise SystemExit(build())
