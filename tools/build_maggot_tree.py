#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Rebuild `101-Maggot Baits` as 章 → 場面 — no text touched.

The flat book is `extract_misc.maggot_baits()`'s output: `pac/bn.ypf` (YU-RIS
`YPF`) unpacked to `ysbin\\ystNNNNN.ybn` (`YSTB` compiled scripts), sorted by the
numeric script index, each script preceded by a `part` record whose text is the
**stem of its original .txt path** taken from `ysbin\\yst_list.ybn`.  So the flat
book already carries 178 scene titles but no chapters — every scene is a `part`,
which `publish.py` would turn into 178 book sections.

The original paths hold the chapter:

    data\\script\\userscript\\05_５章\\505：Ａ：退却するブライアン.txt
    data\\script\\userscript\\06_badルート\\601：張り切るイザベル.txt
    data\\script\\userscript\\08_Ａルート\\843：エピローグ.txt

so the tree is

    part     = 章    the `userscript` sub-folder:
                     01_１章 … 05_５章, 06_badルート, 07_閑話, 08_Ａルート,
                     09_Ｂルート  (+ 附録: the loose `honoi` / `スタッフコメント`)
    section  = 場面  one `.ybn`, titled with its own `NNN：…` name

Only two things are added besides the part/section markers: a 分岐 note on
`505`/`506` (both are the same moment — Brian withdraws in the A route, fights
in the B route; the `Ａ：`/`Ｂ：` prefixes are the authors' own) and the counts.
No record is moved relative to another.

`build_maggot_probe.py` proves the flat book is exactly this per-file parse in
script-index order, so slicing is exact rather than heuristic.

Output: data/nitro_records/101-Maggot Baits-tree.json  (new file; the flat
original stays untouched.)
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_maggot_probe import clean, scripts, usable  # noqa: E402
from emit import TEXT_KINDS, write_book  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
ORIG = DATA / "nitro_records" / "101-Maggot Baits.json"
ROOT = "101-Maggot Baits-tree"

# 章：`userscript` のサブフォルダ名 -> 部タイトル（原フォルダ名は照合用に残す）
CHAPTERS = [
    ("01_１章", "第一部　第一章　〈01_１章〉"),
    ("02_２章", "第二部　第二章　〈02_２章〉"),
    ("03_３章", "第三部　第三章　〈03_３章〉"),
    ("04_４章", "第四部　第四章　〈04_４章〉"),
    ("05_５章", "第五部　第五章　〈05_５章〉"),
    ("06_badルート", "第六部　BADルート（分岐・バッドエンド集）　〈06_badルート〉"),
    ("07_閑話", "第七部　閑話（キャロル過去篇ほか）　〈07_閑話〉"),
    ("08_Ａルート", "第八部　Ａルート　〈08_Ａルート〉"),
    ("09_Ｂルート", "第九部　Ｂルート　〈09_Ｂルート〉"),
]
APPENDIX = ("附録　その他（スタッフコメント・裏話）　〈userscript 直下〉",
            ["honoi", "スタッフコメント"])
# 同じ場面の別ルート：節タイトルに注記を足すだけ（本文は動かさない）
FORK = {
    "505：Ａ：退却するブライアン":
        "　◆ 分岐：Ｂルートでは 506〜507（ブライアンと決戦）",
    "506：Ｂ：彰護とブライアンのバトル":
        "　◆ 分岐：Ａルートでは 505（ブライアン退却）",
}


def main() -> int:
    orig = json.loads(ORIG.read_text(encoding="utf-8"))
    flat = [r for r in orig["records"] if r["kind"] in TEXT_KINDS]
    flat_c = sum(len(r["text"]) for r in flat)

    rows = scripts()
    used = [r for r in rows if r["n"]]
    pos = 0
    for r in used:
        chunk = flat[pos : pos + r["n"]]
        if [(x["kind"], x["speaker"], x["text"]) for x in chunk] != [
            (x["kind"], x["speaker"], x["text"]) for x in r["lines"]
        ]:
            raise SystemExit(f"{r['ys']}: 平铺本第 {pos} 段起对不上")
        pos += r["n"]
    if pos != len(flat):
        raise SystemExit(f"逐文件切分覆盖 {pos} / {len(flat)} 段")
    print(f"逐文件切分：{len(used)} 个 .ybn，按脚本序号拼回与原书逐条一致 ✓"
          f"（{len(flat)} 段 / {flat_c} 字）")
    parts_flat = sum(1 for r in orig["records"] if r["kind"] == "part")
    if parts_flat != len(used):
        raise SystemExit(f"平铺本 part {parts_flat} != 有文本脚本 {len(used)}")

    by = collections.OrderedDict()
    for r in used:
        by.setdefault(r["folder"], []).append(r)
    unknown = [k for k in by if k not in dict(CHAPTERS) and k != "(root)"]
    if unknown:
        raise SystemExit(f"未归类的章：{unknown}")

    out: list[dict] = []
    stats_rows: list[tuple[str, int, int, int]] = []

    def emit_chapter(title: str, scenes: list[dict]) -> None:
        out.append({"kind": "part", "speaker": "", "text": title})
        n_tot = c_tot = 0
        for s in scenes:
            out.append(
                {
                    "kind": "section",
                    "speaker": "",
                    "text": f"▸ {s['label']}{FORK.get(s['label'], '')}",
                }
            )
            out.extend(s["lines"])
            out.append({"kind": "pagebreak", "speaker": "", "text": ""})
            n_tot += s["n"]
            c_tot += s["chars"]
        out.append({"kind": "pagebreak", "speaker": "", "text": ""})
        stats_rows.append((title, len(scenes), n_tot, c_tot))
        print(f"  {title[:40]:<42} {len(scenes):>3} 場 {n_tot:>6} 段 {c_tot:>7} 字")

    for folder, title in CHAPTERS:
        scenes = by.get(folder)
        if not scenes:
            raise SystemExit(f"{folder} 没有场景")
        emit_chapter(title, scenes)

    app_title, app_names = APPENDIX
    app_scenes = [r for r in used if r["folder"] == "(root)"]
    missing = [n for n in app_names if n not in {s["label"] for s in app_scenes}]
    print(f"附録脚本：{[s['label'] for s in app_scenes]}（未出现：{missing or '无'}）")
    emit_chapter(app_title, app_scenes)

    seen = sum(n for _, n, _, _ in stats_rows)
    if seen != len(used):
        raise SystemExit(f"只收录 {seen} / {len(used)} 场")

    new_body = [r for r in out if r["kind"] in TEXT_KINDS]
    new_c = sum(len(r["text"]) for r in new_body)
    print(f"\n正文：新 {len(new_body)} 段 / {new_c} 字   原 {len(flat)} 段 / {flat_c} 字   差 {new_c - flat_c:+d}")
    if len(new_body) != len(flat) or new_c != flat_c:
        raise SystemExit("字数/段数不守恒，拒绝写盘")
    if collections.Counter((r["kind"], r["speaker"], r["text"]) for r in new_body) != collections.Counter(
        (r["kind"], r["speaker"], r["text"]) for r in flat
    ):
        raise SystemExit("正文多重集与原书不一致")
    print("正文多重集（kind/speaker/text）与原书一致 ✓（说话人 57 个保持不变）")

    p = write_book(
        root=ROOT,
        records=out,
        file="pac/bn.ypf",
        codec="cp932",
        engine="yuris",
        tag="生肉",
        title="Maggotbaits（章×場面 重排）",
        note=(
            "从平铺本重排：部=章（剧本原目录 userscript 的 01_１章…05_５章、06_badルート、"
            "07_閑話、08_Ａルート、09_Ｂルート，共 176 場；另 2 場 honoi／スタッフコメント 入附録），"
            "节=場面（每个 .ybn 一场，标题为该脚本原名 NNN：…，取自 ysbin\\yst_list.ybn 的原始 .txt 路径）。"
            "正文一字未删；505（Ａ：退却）与 506〜507（Ｂ：決戦）是同一时刻的两条分支，仅在节标题加注。"
            "引擎实为 YU-RIS（YPF+YSTB），不是 KiriKiri；180 場之外另有 start.txt 零文本。"
        ),
    )
    d = json.loads(p.read_text(encoding="utf-8"))
    got = [r for r in d["records"] if r["kind"] in TEXT_KINDS]
    got_c = sum(len(r["text"]) for r in got)
    print(f"落盘自检：正文 {len(got)} 段 / {got_c} 字  差 {got_c - flat_c:+d}")
    assert len(got) == len(flat) and got_c == flat_c
    assert collections.Counter(
        (r["kind"], r["speaker"], r["text"]) for r in got
    ) == collections.Counter(
        (r["kind"], r["speaker"], r["text"]) for r in flat
    ), "落盘后正文集合变化"
    print(f"标记：part {sum(1 for r in out if r['kind'] == 'part')} / "
          f"section {sum(1 for r in out if r['kind'] == 'section')} / "
          f"pagebreak {sum(1 for r in out if r['kind'] == 'pagebreak')}")
    print(f"stats：{d['stats']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
