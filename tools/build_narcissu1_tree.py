#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""`98001-narcissu` -> chapter tree, text untouched.

What the script itself says
---------------------------
`nscript.dat` names every chapter in `$sys_midasi`, the string the engine shows
at the top of the text window:

    *image    序章                 *honpen6  一号公路／２／３
    *honpen2  ７Ｆ                 *honpen7  艾歌
    *honpen3  银色的酷派            *honpen8  那耳喀索斯
    *honpen4  地图                 *honpen9  白石建筑公司
    *honpen5  翡翠色的大海／２／３

and then repeats the whole story a second time with voiced scripts
(`*image_voice`, `*honpen2_voice` … `*honpen9_voice`, every midasi suffixed
`ＶＯＩＣＥＤ`).  The flat record therefore holds the story twice (2,836 段 /
37,398 字 and 2,989 段 / 37,399 字); deleting one copy would change the
character count, so both are kept and the voiced one is its own part — a reader
reads 第一部 and stops.

Before the story the file also carries the game's staff notes (`*tc1`, `*tc12`,
`*ns01`–`*ns06`) and the Chinese patch's KFC team essays (`*kfc01`–`*kfc10`).
Those are not narrative: they go to two appendix parts.

Text is never edited and no record is dropped: all 6,406 段 / 85,017 字 of the
flat record are re-emitted, only re-grouped.  The character count must match.

Output: data/nitro_records/98001-narcissu-tree.json (new file; the flat record
stays), plus an entry in data/engine_trials/struct_short.json.
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_nscripter as NS  # noqa: E402
from emit import TEXT_KINDS, write_book  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
ORIG = DATA / "nitro_records" / "98001-narcissu.json"
TRIAL = DATA / "engine_trials" / "struct_short.json"
ROOT = "98001-narcissu-tree"
SCRIPT = Path(r"F:\Galgame\_extract\98001-narcissu\ナルキッソス\nscript.dat")

MAIN = [
    ("image", "序章"),
    ("honpen2", "第1章　７Ｆ"),
    ("honpen3", "第2章　银色的酷派"),
    ("honpen4", "第3章　地图"),
    ("honpen5", "第4章　翡翠色的大海（一〜三）"),
    ("honpen6", "第5章　一号公路（一〜三）"),
    ("honpen7", "第6章　艾歌"),
    ("honpen8", "第7章　那耳喀索斯"),
    ("honpen9", "第8章　白石建筑公司"),
]
VOICED = [(f"{lab}_voice", f"{title}　ＶＯＩＣＥＤ") for lab, title in MAIN]
STAFF = [
    ("tc1", "标题画面署名（ＳＴＡＧＥ　ＮＡＮＡ　ＶＯＬ２４）"),
    ("tc12", "选单：制作创意／制作后记／关于内容／鸣谢／关于中文化"),
    ("ns01", "制作创意"),
    ("ns02", "制作后记"),
    ("ns03", "关于内容"),
    ("ns04", "鸣谢"),
    ("ns06", "关于中文化（ＫＦＣ 组介绍入口）"),
]
KFC = [f"kfc{i:02d}" for i in (1, 2, 4, 5, 6, 7, 8, 9, 10)]

PART1 = "第一部　正篇（无配音）"
PART2 = "第二部　正篇（有配音版　ＶＯＩＣＥＤ；同一剧本的另一次汉化，用词有细微差异）"
PART3 = "附录一　原作「制作创意・后记・鸣谢・关于中文化」"
PART4 = "附录二　汉化组「ＫＦＣ」感言"


def merge_trial(book: str, payload: dict) -> None:
    TRIAL.parent.mkdir(parents=True, exist_ok=True)
    doc = json.loads(TRIAL.read_text(encoding="utf-8")) if TRIAL.exists() else {}
    doc[book] = payload
    TRIAL.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")


def blocks() -> list[tuple[str, list[str]]]:
    """The script as (label, lines) slices, in file order."""
    text = NS.decode_nsc(SCRIPT.read_bytes())
    lines = text.splitlines()
    starts = [(i, l.strip()[1:].split()[0]) for i, l in enumerate(lines) if l.strip().startswith("*")]
    out = []
    for k, (i, name) in enumerate(starts):
        end = starts[k + 1][0] if k + 1 < len(starts) else len(lines)
        out.append((name, lines[i:end]))
    return out


def parse_block(lines: list[str]) -> list[dict]:
    return NS.split_bracket_speakers(NS.parse_script("\n".join(lines)))


def align(flat: list[dict], slices: list[tuple[str, list[dict]]]) -> list[str]:
    """Give every flat record the label of the block it starts in.

    `merge_continuations` runs over the whole file, so one record can straddle a
    label boundary; it is attributed to the block that opened it, and the
    concatenation is checked against the flat text at every step.
    """
    flat_list = [(bi, rec) for bi, (name, recs) in enumerate(slices) for rec in recs]
    labels = [name for name, _ in slices]
    out: list[str] = []
    i = 0
    for want in flat:
        acc = ""
        first = None
        while acc != want["text"]:
            if i >= len(flat_list):
                raise SystemExit(f"对齐失败：{want['text'][:30]!r}")
            bi, rec = flat_list[i]
            if rec["kind"] != want["kind"] or rec["speaker"] != want["speaker"]:
                raise SystemExit(f"对齐类型不符：{rec} vs {want}")
            if first is None:
                first = bi
            acc += rec["text"]
            if not want["text"].startswith(acc):
                raise SystemExit(f"对齐文本不符：{acc[:30]!r} vs {want['text'][:30]!r}")
            i += 1
        out.append(labels[first])
    if i != len(flat_list):
        raise SystemExit(f"对齐后仍有 {len(flat_list) - i} 条块记录未消费")
    return out


def main() -> int:
    flat = json.loads(ORIG.read_text(encoding="utf-8"))["records"]
    flat = [r for r in flat if r["kind"] in TEXT_KINDS]
    orig_n, orig_c = len(flat), sum(len(r["text"]) for r in flat)

    sliced = [(name, parse_block(lines)) for name, lines in blocks()]
    tags = align(flat, sliced)
    print(f"对齐校验：{orig_n} 段 / {orig_c} 字  与 {len(sliced)} 个 label 块对齐 ✓")

    by_label: dict[str, list[dict]] = collections.defaultdict(list)
    for rec, lab in zip(flat, tags):
        by_label[lab].append(rec)

    out: list[dict] = []
    parts: list[dict] = []

    def emit_part(title: str) -> None:
        out.append({"kind": "part", "speaker": "", "text": title})
        parts.append({"part": title, "sections": []})

    def emit_section(title: str, labels: list[str], note: str = "") -> None:
        recs_here = [r for lab in labels for r in by_label.get(lab, [])]
        n = len(recs_here)
        c = sum(len(r["text"]) for r in recs_here)
        out.append({"kind": "section", "speaker": "", "text": title})
        out.extend({"kind": r["kind"], "speaker": r["speaker"], "text": r["text"]} for r in recs_here)
        out.append({"kind": "pagebreak", "speaker": "", "text": ""})
        row = {"section": title, "labels": labels, "records": n, "chars": c}
        if note:
            row["note"] = note
        parts[-1]["sections"].append(row)
        print(f"  {title[:52]:<54} {n:>4} 段 {c:>6} 字")

    emit_part(PART1)
    for lab, title in MAIN:
        emit_section(title, [lab])
    emit_part(PART2)
    for lab, title in VOICED:
        emit_section(title, [lab])
    emit_part(PART3)
    for lab, title in STAFF:
        emit_section(title, [lab], note="非剧情：制作组说明")
    emit_part(PART4)
    for lab in KFC:
        recs_here = by_label.get(lab, [])
        head = recs_here[0]["text"].lstrip("★☆ ").strip() if recs_here else ""
        title = f"汉化组：{head[:28]}（{lab}）" if head else f"汉化组：{lab}（脚本只有 goto，无正文）"
        emit_section(title, [lab], note="非剧情：汉化组感言")

    leftover = {lab: recs for lab, recs in by_label.items() if recs and lab not in {
        x for x, _ in MAIN + VOICED + STAFF + [(k, "") for k in KFC]
    }}
    if leftover:
        raise SystemExit(f"有 label 未归类：{list(leftover)}")

    body = [r for r in out if r["kind"] in TEXT_KINDS]
    n, c = len(body), sum(len(r["text"]) for r in body)
    print(f"\n正文合计 {n} 段 / {c} 字   原书 {orig_n} 段 / {orig_c} 字")
    if n != orig_n or c != orig_c:
        raise SystemExit("字数/段数不守恒，拒绝写盘")

    out_path = write_book(
        root=ROOT,
        records=out,
        file="nscript.dat",
        codec="cp932",
        engine="nscripter",
        tag="熟肉",
        title="ナルキッソス（narcissu　1st）　章别编",
        note=(
            "从平铺本重排：章名取脚本自己写进 $sys_midasi 的标题（序章／７Ｆ／银色的酷派／地图／"
            "翡翠色的大海／一号公路／艾歌／那耳喀索斯／白石建筑公司）。"
            "nscript.dat 把全篇写了两遍（无配音 *_ 与有配音 *_voice），平铺记录因此是 85,017 字＝"
            "本篇两遍；两份是同一剧本的两次汉化（用词有细微差异，非逐字相同），删一份会改变字数，"
            "故保留为「第二部 ＶＯＩＣＥＤ」。"
            "原作 staff 说明（*tc1/*ns01–06）与汉化组 KFC 感言（*kfc01–10）单列两个附录。"
            "正文逐条搬移、一字未删。"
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

    # the voiced scripts are a *second* translation of the same draft, so count
    # the wording differences as a multiset rather than by position.
    diffs = {}
    for (lab, _), (vlab, _t) in zip(MAIN, VOICED):
        a = collections.Counter(r["text"] for r in by_label.get(lab, []))
        b = collections.Counter(r["text"] for r in by_label.get(vlab, []))
        only_a, only_b = a - b, b - a
        diffs[lab] = {
            "records": [sum(a.values()), sum(b.values())],
            "chars": [
                sum(len(r["text"]) for r in by_label.get(lab, [])),
                sum(len(r["text"]) for r in by_label.get(vlab, [])),
            ],
            "only_plain": sum(only_a.values()),
            "only_voiced": sum(only_b.values()),
            "examples": [t[:40] for t in list(only_a)[:2]] + [t[:40] for t in list(only_b)[:2]],
        }
    merge_trial(
        ROOT,
        {
            "book": ROOT,
            "source": str(SCRIPT),
            "engine": "nscripter nscript.dat",
            "parts": parts,
            "total": {"parts": len(parts), "records": n, "chars": c},
            "flat": {"records": orig_n, "chars": orig_c},
            "evidence": {"labels": len(sliced), "chapter_titles": dict(MAIN), "voiced": dict(VOICED)},
            "voiced_vs_plain": diffs,
            "caveats": [
                "平铺记录把全篇印了两遍（无配音 + 有配音），本树保留第二部为 ＶＯＩＣＥＤ，读者只看第一部",
                "有/无配音两份是同一剧本的两次汉化：用词差异约 10 处（见 voiced_vs_plain，例如「早已失去了作用」对「早已作用」、「她的笑容」对「他的笑容」），序章有配音版另多 2 段",
                "「汉化组 KFC 感言」与「原作 staff 说明」是文档而非剧情，已放两个附录",
            ],
        },
    )
    print(f"结构诊断 -> {TRIAL.relative_to(DATA.parent)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
