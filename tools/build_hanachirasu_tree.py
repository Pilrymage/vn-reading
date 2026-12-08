#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""`064-Hanachirasu` -> chapter/幕 tree, text untouched.

What the scripts themselves say
-------------------------------
The Chinese patch installs 31 loose `cn_*.nps` scripts.  The story is five
files chained by `<A HREF="cn_刃鸣_NN.nps">`, and each one opens on a chapter
card whose *background name* is the chapter title:

    cn_刃鸣_01.nps  第一章_花の刻        cn_刃鸣_04.nps  第四章_鬼哭街
    cn_刃鸣_02.nps  第二章_火炎陣        cn_刃鸣_05.nps  終章_風の塔
    cn_刃鸣_03.nps  第三章_昼の月

Inside a chapter, `<MARKER NAME="#桂葉ＥＤ分岐終了">` / `#弓ＥＤ` / `#一輪ＥＤ` /
`#笙ＥＤ` / `#ハナチラスＥＤ` mark where a branch ending rejoins; the standalone
`cn_刃鸣_ed02..ed06.nps` are the ending scripts themselves.

The other 18 scripts are the game's **strategy layer** (尼子野望 mode): turn
head, map, internal affairs, diplomacy, intel, war, interception, CPU turns.
The flat book prints them first because the extractor sorted filenames, which is
why it opens on `#行動決定表` instead of on the story.

Text is never edited and no record is dropped: the flat record's 7,392 段 /
146,139 字 are re-emitted, only re-grouped and re-ordered (story first, strategy
layer as its own part).  Character count must match exactly.

Output: data/nitro_records/064-Hanachirasu-tree.json (new file; the flat record
stays), plus an entry in data/engine_trials/struct_short.json.
"""
from __future__ import annotations

import collections
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_nitroplus as N  # noqa: E402
from emit import TEXT_KINDS, write_book  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
ORIG = DATA / "nitro_records" / "064-Hanachirasu.json"
TRIAL = DATA / "engine_trials" / "struct_short.json"
ROOT = "064-Hanachirasu-tree"
SCRIPT_DIR = Path(r"F:\Galgame\_extract\064-Hanachirasu\script")

HREF = re.compile(r"<A\s+HREF=\"([^\"]*)\"", re.I)
MARKER = re.compile(r"<MARKER\s+NAME=\"([^\"]*)\"", re.I)
CHAPTER_CARD = re.compile(r"SRC=\"((?:第[^\"]*章|終章)[^\"]*)\"", re.I)

PART_PROLOGUE = "第一部　序章（プロローグ・标题选单・操作说明）"
PART_MAIN = "第二部　本篇　五章"
PART_ENDING = "第三部　各结局（ED02–ED06）"
PART_STRATEGY = "第四部　戦略層「尼子野望」模式"
PART_EXTRA = "附录　鉴赏模式与菜单"

CHAPTERS = [
    ("第一章　花の刻", "cn_刃鸣_01.nps"),
    ("第二章　火炎陣", "cn_刃鸣_02.nps"),
    ("第三章　昼の月", "cn_刃鸣_03.nps"),
    ("第四章　鬼哭街", "cn_刃鸣_04.nps"),
    ("終章　風の塔", "cn_刃鸣_05.nps"),
]
ENDINGS = [
    ("ＥＤ02", "cn_刃鸣_ed02.nps"),
    ("ＥＤ03", "cn_刃鸣_ed03.nps"),
    ("ＥＤ04", "cn_刃鸣_ed04.nps"),
    ("ＥＤ05", "cn_刃鸣_ed05.nps"),
    ("ＥＤ06（真・结局）", "cn_刃鸣_ed06.nps"),
]
# the strategy layer, in the order a player meets it, not filename order
STRATEGY = [
    ("势力选择・行动国决定（含 内政／行动选择 指令行）", "cn_决定行动国.nps"),
    ("行动选择", "cn_行动选择.nps"),
    ("回合头（各势力收支）", "cn_回头.nps"),
    ("地图视图（支配状况）", "cn_地图视图.nps"),
    ("内政", "cn_内政.nps"),
    ("外交", "cn_外交.nps"),
    ("情报", "cn_情报.nps"),
    ("谋略", "cn_谋略.nps"),
    ("战争（侵略）", "cn_战争.nps"),
    ("迎击", "cn_迎击.nps"),
    ("战斗前事件", "cn_战斗前ev.nps"),
    ("ＣＰＵ：府厅", "cn_CPU府厅.nps"),
    ("ＣＰＵ：戒严", "cn_CPU戒严.nps"),
    ("ＣＰＵ：泷川", "cn_CPU泷川.nps"),
    ("ＣＰＵ：矛", "cn_CPU矛.nps"),
    ("游戏结束", "cn_游戏结束.nps"),
]
EXTRA = [
    ("鉴赏模式（ＣＧ）", "cn_ex_cgmode.nps"),
    ("影片模式", "cn_ex_movie.nps"),
    ("音乐模式", "cn_ex_sound.nps"),
    ("主菜单", "cn_h_menu.nps"),
]


def merge_trial(book: str, payload: dict) -> None:
    TRIAL.parent.mkdir(parents=True, exist_ok=True)
    doc = json.loads(TRIAL.read_text(encoding="utf-8")) if TRIAL.exists() else {}
    doc[book] = payload
    TRIAL.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")


def replay() -> tuple[list[dict], dict[str, list[dict]]]:
    """The flat book's records, each tagged with the script it came from."""
    files = sorted(SCRIPT_DIR.rglob("cn_*.nps"), key=lambda p: p.name)
    per_file: dict[str, list[dict]] = {}
    tagged: list[tuple[dict, str]] = []
    for f in files:
        text = N.decode_mixed_gbk(f.read_bytes())
        recs, _status = N.parse_document(text, "gbk")
        per_file[f.name] = recs
        tagged.extend((r, f.name) for r in recs)
    out: list[dict] = []
    for rec, src in tagged:
        if not rec["text"]:
            continue
        if out:
            prev = out[-1]
            same_voice = prev["speaker"] == rec["speaker"] and prev["kind"] == rec["kind"]
            open_end = not re.search(
                r"[\u3002\uff01\uff1f\u2026\u300d\u300f\uff09)！？]$", prev["text"].rstrip()
            )
            starts_new = rec["text"].startswith(("「", "『", "【"))
            if same_voice and open_end and not starts_new and rec["kind"] != "status":
                prev["text"] = prev["text"] + rec["text"]
                continue
        out.append({"kind": rec["kind"], "speaker": rec["speaker"], "text": rec["text"], "src": src})
    return out, per_file


def file_facts(name: str) -> dict:
    text = N.decode_mixed_gbk((SCRIPT_DIR / name).read_bytes())
    cards = CHAPTER_CARD.findall(text)
    return {
        "file": name,
        "bytes": (SCRIPT_DIR / name).stat().st_size,
        "markers": MARKER.findall(text),
        "hrefs": HREF.findall(text),
        "chapter_card": cards[0] if cards else "",
    }


def main() -> int:
    recs, _per_file = replay()
    flat = json.loads(ORIG.read_text(encoding="utf-8"))["records"]
    flat = [r for r in flat if r["kind"] in TEXT_KINDS]
    if len(recs) != len(flat) or any(
        a["kind"] != b["kind"] or a["speaker"] != b["speaker"] or a["text"] != b["text"]
        for a, b in zip(recs, flat)
    ):
        raise SystemExit("replay 与平铺记录不一致，拒绝重建")
    orig_n, orig_c = len(flat), sum(len(r["text"]) for r in flat)
    print(f"回放校验：{orig_n} 段 / {orig_c} 字  与原记录逐条一致 ✓")

    by_file: dict[str, list[dict]] = collections.defaultdict(list)
    for r in recs:
        by_file[r["src"]].append(r)

    out: list[dict] = []
    parts: list[dict] = []
    used: collections.Counter = collections.Counter()

    def emit_part(title: str) -> None:
        out.append({"kind": "part", "speaker": "", "text": title})
        parts.append({"part": title, "sections": []})

    def emit_section(title: str, name: str, note: str = "") -> None:
        recs_here = by_file.get(name, [])
        if not recs_here:
            return
        used[name] += 1
        n = len(recs_here)
        c = sum(len(r["text"]) for r in recs_here)
        sp = collections.Counter(r["speaker"] for r in recs_here if r["kind"] == "speech")
        out.append({"kind": "section", "speaker": "", "text": title})
        out.extend({"kind": r["kind"], "speaker": r["speaker"], "text": r["text"]} for r in recs_here)
        out.append({"kind": "pagebreak", "speaker": "", "text": ""})
        facts = file_facts(name)
        branch = [m for m in facts["markers"] if "ＥＤ" in m or "ED" in m.upper()][:8]
        row = {
            "section": title,
            "file": name,
            "records": n,
            "chars": c,
            "top_speakers": sp.most_common(3),
            "chapter_card": facts["chapter_card"],
            "marker_count": len(facts["markers"]),
            "branch_markers": branch,
        }
        if note:
            row["note"] = note
        parts[-1]["sections"].append(row)
        print(f"  {title[:50]:<52} {n:>4} 段 {c:>6} 字  {sp.most_common(3)}")

    # ---- 第一部: prologue + title menu -------------------------------------
    emit_part(PART_PROLOGUE)
    emit_section(
        "序章　プロローグ（时值战国…不死军现身旧帝都；含「野望」模式入口与操作说明）",
        "cn_游戏开始.nps",
        note="同一文件里还有 #開始選択 选单、#マニュアル 操作说明、#ヒント Ｑ＆Ａ",
    )

    # ---- 第二部: the five chapters ----------------------------------------
    emit_part(PART_MAIN)
    for title, name in CHAPTERS:
        facts = file_facts(name)
        ends = [m.lstrip("#") for m in facts["markers"] if "ＥＤ" in m or "ＥＤ" in m]
        note = f"章末分歧：{'／'.join(ends)}" if ends else ""
        card = facts["chapter_card"].replace("_", "　")
        sec = f"{title}　（{card}・{name}）" if card else f"{title}　（{name}）"
        emit_section(sec, name, note=note)

    # ---- 第三部: the ending scripts ---------------------------------------
    emit_part(PART_ENDING)
    for title, name in ENDINGS:
        emit_section(f"{title}　（{name}）", name)

    # ---- 第四部: the strategy layer ---------------------------------------
    emit_part(PART_STRATEGY)
    for title, name in STRATEGY:
        emit_section(f"{title}　（{name}）", name, note="非剧情：战略层事件与提示文本")
    # a script whose only lines were stitched onto a neighbour's record has no
    # records of its own; that is normal (see merge_continuations), not a leak.
    silent = [
        f.name
        for f in sorted(SCRIPT_DIR.rglob("cn_*.nps"))
        if f.name not in used and by_file.get(f.name)
    ]

    # ---- 附录: gallery modes ---------------------------------------------
    emit_part(PART_EXTRA)
    for title, name in EXTRA:
        emit_section(f"{title}　（{name}）", name, note="非剧情：界面文字")
    if silent:
        print(f"（{len(silent)} 个脚本的文本被并入相邻记录：{silent}）")

    body = [r for r in out if r["kind"] in TEXT_KINDS]
    n, c = len(body), sum(len(r["text"]) for r in body)
    print(f"\n正文合计 {n} 段 / {c} 字   原书 {orig_n} 段 / {orig_c} 字")
    if n != orig_n or c != orig_c:
        raise SystemExit("字数/段数不守恒，拒绝写盘")

    out_path = write_book(
        root=ROOT,
        records=out,
        file="cn_*.nps",
        codec="gbk+mixed",
        engine="nitroplus",
        tag="熟肉",
        title="刃鳴散らす（花散る）　章别编",
        note=(
            "从平铺本重排：部=存档层次，节=一章一幕。章名取自各章开场背景图名"
            "（第一章_花の刻／第二章_火炎陣／第三章_昼の月／第四章_鬼哭街／終章_風の塔），"
            "链路由 <A HREF=\"cn_刃鸣_NN.nps\"> 串成单链。平铺本按文件名排序，所以开篇是战略层的"
            "「#行動決定表」，本篇被夹在中间；本树把本篇提前，战略层（尼子野望）单列第四部。"
            "正文逐条搬移、一字未删，仅新增 part/section 标记。"
        ),
    )

    d = json.loads(out_path.read_text(encoding="utf-8"))
    got = [r for r in d["records"] if r["kind"] in TEXT_KINDS]
    got_c = sum(len(r["text"]) for r in got)
    print(f"落盘自检：正文 {len(got)} 段 / {got_c} 字  差 {got_c - orig_c:+d}")
    if len(got) != orig_n or got_c != orig_c:
        raise SystemExit("落盘后不守恒")
    if collections.Counter((r["kind"], r["speaker"], r["text"]) for r in got) != collections.Counter(
        (r["kind"], r["speaker"], r["text"]) for r in flat
    ):
        raise SystemExit("记录集合发生变化")
    print("记录集合与原书逐一对应 ✓")

    merge_trial(
        ROOT,
        {
            "book": ROOT,
            "source": str(SCRIPT_DIR),
            "engine": "nitroplus loose .nps (GBK 汉化补丁)",
            "parts": parts,
            "total": {"parts": len(parts), "records": n, "chars": c},
            "flat": {"records": orig_n, "chars": orig_c},
            "evidence": {
                "chapter_cards": {n: file_facts(n)["chapter_card"] for _, n in CHAPTERS},
                "chain": {n: file_facts(n)["hrefs"] for _, n in CHAPTERS},
                "strategy_files": [n for _, n in STRATEGY],
            },
            "caveats": [
                "平铺本按文件名排序，开篇是战略层；本树把本篇（5 章）提到前面，战略层单列",
                "章内 <MARKER> 只有章号与章末分歧点（桂葉／弓／一輪／笙／ハナチラスＥＤ），"
                "没有更细的场景边界，故一幕=一章",
                "战略层 13 个脚本的文本是事件提示而非叙事，已单列第四部，读者可跳过",
            ],
        },
    )
    print(f"结构诊断 -> {TRIAL.relative_to(DATA.parent)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
