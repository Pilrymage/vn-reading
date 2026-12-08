#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Rebuild `092-Swan Song` as 幕 → 場 → 脚本（.ks）— no text touched.

The flat book is `kirikiri:merged`: all 154 scenario `.ks` of `data.xp3`
concatenated in **path order**, so it opens on `$~ssa037.ks` and reads
`endinga.ks`, `endingb.ks`, `ssa001.ks`… — alphabetical, not narrative. The
story order is declared by the game itself, in `scenario/scr.ks`:

    ;□PROLOGO            [chapter no="1"]  [call storage="ssa001.ks"] …
    ;□ATTO PRIMO SCENA1  [chapter no="2"]  …
    ;□ATTO SECONDO …     ;□Intermezzo (37) ;□ATTO TERZO … ;□ATTO QUARTO …
    ;□EPILOGO (38)       then *ROOT2 → ssb001…ssb008 (the second route)

and each `.ks` opens with a storyboard note giving the place and the time of
day (`;//CONTE0006　体育館内部（夜、照明なし）`). So:

    part     = 幕       PROLOGO / ATTO PRIMO / ATTO SECONDO / Intermezzo /
                        ATTO TERZO / ATTO QUARTO / EPILOGO / 第二の道(ROOT2)
    section  = 場       one `[chapter no="N"]` block of `scr.ks`, i.e. SCENA n
    section  = 脚本     one `.ks`, titled with its own `;//` note (place + 夜/昼/朝)

`build_swan_probe.py` proves the flat book is exactly `engine_kirikiri_ks`'s
per-file parse in path order (12,653 records), so slicing the book per file is
exact rather than heuristic: the slices, put back in path order, must equal the
flat body record for record before anything is written.

Files the master script never calls are kept (nothing may be deleted) in an
appendix: `$~ssa037.ks` (xp3brute's `$~` duplicate of ssa037.ks),
`ssa101aa.ks` (an uncalled variant), `ssb002b.ks` (its call line is commented
out in scr.ks).

Output: data/nitro_records/092-Swan Song-story.json  (new file; the flat
original stays untouched.)
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_swan_probe as P  # noqa: E402
from emit import write_book, TEXT_KINDS  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
ORIG = DATA / "nitro_records" / "092-Swan Song.json"
ROOT = "092-Swan Song-story"

# 幕：按 scr.ks 自己的 `;□…` 横幅归组。同一幕可能被切成多段声明
# （ATTO TERZO SCENA9 出现两次、ATTO QUARTO SCENA5 被 THE REVELATION 隔开），
# 所以这里按「横幅名 → 幕」映射，而不是按出现位置硬切。
ACTS = [
    ("PROLOGO", "第一幕　PROLOGO（序曲）"),
    ("ATTO PRIMO", "第二幕　ATTO PRIMO（第一幕）"),
    ("ATTO SECONDO", "第三幕　ATTO SECONDO（第二幕）"),
    ("Intermezzo", "第四幕　Intermezzo（間奏曲）"),
    ("ATTO TERZO", "第五幕　ATTO TERZO（第三幕）"),
    ("ATTO QUARTO", "第六幕　ATTO QUARTO（第四幕）"),
    ("EPILOGO", "第七幕　EPILOGO（終曲）"),
]
SPECIAL_IN = {  # 插在幕中间的「特殊章」，跟着所在幕走（它们在脚本里就在那个位置）
    "The Grand Inquisitor": "ATTO TERZO",
    "A world which can be seen": "ATTO QUARTO",
    "THE REVELATION": "ATTO QUARTO",
    "A goal for the final": "EPILOGO",
    "THE GENESIS": "ROOT2",
}
ROOT2_TITLE = "第八幕　第二の道（ROOT2・妙子視点）"


def scene_detail(row: dict, files: list[str]) -> str:
    """`chapter no=6・7 本`; `scr.ks` 里 `*ROOT2` 之后的第一段没有 chapter 号。"""
    head = f"chapter no={row['chapter']}・" if row["chapter"] else ""
    return f"{head}{len(files)} 本"


def act_of(row: dict) -> str:
    """Row → act key. `ROOT2` rows keep their banner but belong to the 2nd route."""
    act = row["act"]
    if row.get("route") == "root2":
        return "ROOT2"
    if act in SPECIAL_IN:
        return SPECIAL_IN[act]
    for key, _title in ACTS:
        if act.startswith(key):
            return key
    raise SystemExit(f"未归类的幕：{act!r}（第 {row['chapter']} 章）")


def main() -> int:
    if not P.SRC.exists():
        raise SystemExit(f"未找到解包目录 {P.SRC}；见 build_swan_probe.py 的 docstring")

    orig = json.loads(ORIG.read_text(encoding="utf-8"))
    body = [r for r in orig["records"] if r["kind"] in TEXT_KINDS]
    body_c = sum(len(r["text"]) for r in body)
    print(f"平铺原书：{len(orig['records'])} 条记录，其中正文 {len(body)} 段 / {body_c} 字")

    # --- 逐文件切平铺本：顺序必须与 engine_kirikiri_ks.main() 一致 ----------
    # 切分只搬位置；说话人另走 parse_ks_named()（`;//【名前】` 注释），逐条对齐后
    # 只替换 speaker 字段，kind/text 由下面的断言逐条核对。
    merged = P.K.collect_from_dir(P.SRC)
    story = {n: v for n, v in merged.items() if "scenario" in n.lower() and "macro" not in n.lower()}
    order = sorted(story)
    slices: dict[str, list[dict]] = {}
    pos = 0
    n_spk = 0
    for name in order:
        got = [r for r in P.K.parse_ks(story[name][0]) if r["text"]]
        named = [r for r in P.parse_ks_named(story[name][0]) if r["text"]]
        if len(named) != len(got):
            raise SystemExit(f"{name}: 命名回放段数 {len(named)} 与 {len(got)} 不符")
        if [(r["kind"], r["text"]) for r in named] != [(r["kind"], r["text"]) for r in got]:
            raise SystemExit(f"{name}: 命名回放改动了 kind/text，拒绝使用")
        chunk = []
        for old, new in zip(body[pos : pos + len(got)], named):
            if old["text"] != new["text"]:
                raise SystemExit(f"{name}: 切分与命名回放错位")
            if new["speaker"] and new["speaker"] != old["speaker"]:
                n_spk += 1
                chunk.append({"kind": old["kind"], "speaker": new["speaker"], "text": old["text"]})
            else:
                chunk.append(old)
        slices[Path(name).name] = chunk
        pos += len(got)
    if pos != len(body):
        raise SystemExit(f"逐文件切分只覆盖 {pos} / {len(body)} 段")
    replay = [r for name in order for r in slices[Path(name).name]]
    if not all(
        a["kind"] == b["kind"] and a["text"] == b["text"] for a, b in zip(replay, body)
    ):
        raise SystemExit("按路径顺序拼回与原书不一致，切分不可信")
    named_n = sum(1 for r in replay if r["speaker"])
    print(
        f"逐文件切分：{len(order)} 个 .ks，按路径顺序拼回与原书逐条一致 ✓"
        f"  说话人：{sum(1 for r in body if r['speaker'])} → {named_n} 段有名（改 {n_spk} 条）"
    )

    info = {Path(n).name: {"label": P.scene_label(story[n][0]), "path": n} for n in order}
    rows = P.parse_scr(P.read(next(P.SRC.rglob("scr.ks"))))
    declared = {f for r in rows for f in r["files"]}
    print(f"scr.ks：{len(rows)} 场，声明 {len(declared)} 个脚本；未声明 {sorted(set(slices) - declared)}")

    out: list[dict] = []
    used: set[str] = set()
    part_rows: list[tuple[str, int, int]] = []
    unknown = [n for n in slices if n not in info]

    def emit_file(fname: str) -> tuple[int, int]:
        recs = slices[fname]
        if not recs:
            return 0, 0
        lab = info[fname]["label"]
        tag = P.time_tag(lab)
        title = f"▸ {fname}"
        if lab:
            title += f"　{lab}"
        if tag and tag not in lab:
            title += f"　〔{tag}〕"
        out.append({"kind": "section", "speaker": "", "text": title})
        out.extend(recs)
        used.add(fname)
        return len(recs), sum(len(r["text"]) for r in recs)

    current = None
    for key, title in ACTS:
        group = [r for r in rows if act_of(r) == key]
        if not group:
            continue
        n_tot = c_tot = 0
        out.append({"kind": "part", "speaker": "", "text": title})
        multi = len(group) > 1
        scenes = 0
        for r in group:
            files = [f for f in r["files"] if f not in used]
            if multi and files:
                out.append(
                    {
                        "kind": "section",
                        "speaker": "",
                        "text": f"◆ {r['act']}　（{scene_detail(r, files)}）",
                    }
                )
                scenes += 1
            for f in files:
                n, c = emit_file(f)
                n_tot += n
                c_tot += c
            if multi and files:
                out.append({"kind": "pagebreak", "speaker": "", "text": ""})
        part_rows.append((title, n_tot, c_tot, scenes))
        print(f"  {title:<40} {n_tot:>6} 段 {c_tot:>8} 字  {scenes or 1} 場")
        out.append({"kind": "pagebreak", "speaker": "", "text": ""})

    # --- 第二の道（ROOT2）--------------------------------------------------
    root2 = [r for r in rows if r.get("route") == "root2"]
    if root2:
        n_tot = c_tot = 0
        scenes = 0
        out.append({"kind": "part", "speaker": "", "text": ROOT2_TITLE})
        for r in root2:
            files = [f for f in r["files"] if f not in used]
            if not files:
                continue
            out.append(
                {
                    "kind": "section",
                    "speaker": "",
                    "text": f"◆ {r['act']}　（{scene_detail(r, files)}）",
                }
            )
            scenes += 1
            for f in files:
                n, c = emit_file(f)
                n_tot += n
                c_tot += c
            out.append({"kind": "pagebreak", "speaker": "", "text": ""})
        part_rows.append((ROOT2_TITLE, n_tot, c_tot))
        print(f"  {ROOT2_TITLE:<40} {n_tot:>6} 段 {c_tot:>8} 字  {scenes} 場")

    # --- 附录：剧本主表没调用的脚本（一律保留，不删）-----------------------
    rest = [f for f in slices if f not in used and slices[f]]
    empty = sorted(f for f in slices if not slices[f])
    if rest:
        out.append({"kind": "part", "speaker": "", "text": "附録　未被剧本主表调用的脚本"})
        out.append(
            {
                "kind": "section",
                "speaker": "",
                "text": "※ scr.ks 没有 `call` 到这些文件，但它们在 data.xp3 里且已抽入正文；按「一字不删」原则整段保留。",
            }
        )
        n_tot = c_tot = 0
        for f in rest:
            n, c = emit_file(f)
            n_tot += n
            c_tot += c
            out.append({"kind": "pagebreak", "speaker": "", "text": ""})
        part_rows.append(("附録", n_tot, c_tot))
        print(f"  附録 {rest}  {n_tot} 段 {c_tot} 字（无正文不列节：{empty}）")

    # --- 守恒校验 ----------------------------------------------------------
    new_body = [r for r in out if r["kind"] in TEXT_KINDS]
    new_c = sum(len(r["text"]) for r in new_body)
    print(f"\n正文：新 {len(new_body)} 段 / {new_c} 字   原 {len(body)} 段 / {body_c} 字   差 {new_c - body_c:+d}")
    if len(new_body) != len(body) or new_c != body_c:
        raise SystemExit("字数/段数不守恒，拒绝写盘")
    if collections.Counter((r["kind"], r["text"]) for r in new_body) != collections.Counter(
        (r["kind"], r["text"]) for r in body
    ):
        raise SystemExit("正文多重集与原书不一致")
    print("正文多重集（kind/text）与原书一致 ✓（speaker 已按 ;//【…】修正，顺序按 scr.ks 重排）")

    parts = sum(1 for r in out if r["kind"] == "part")
    secs = sum(1 for r in out if r["kind"] == "section")
    print(f"新增标记：part {parts} / section {secs} / pagebreak {sum(1 for r in out if r['kind']=='pagebreak')}")

    p = write_book(
        root=ROOT,
        records=out,
        file="kirikiri:merged",
        codec="cp932",
        engine="kirikiri",
        tag="生肉",
        title="Swan Song（幕×場×脚本 重排）",
        note=(
            "从平铺本重排：部=幕（scr.ks 的 ;□PROLOGO / ATTO PRIMO..QUARTO / Intermezzo / EPILOGO 横幅，"
            "第二の道为 *ROOT2 分支），节=場（[chapter no=N] 块）与单个 .ks 脚本（标题取该脚本首行 ;// 分镜注释，"
            "含地点与昼夜）。正文一字未删，只新增 part/section/pagebreak 标记；"
            "平铺本按路径字母序排列，本版按 scr.ks 声明的调用顺序重排。"
            "未被 scr.ks 调用的 3 个脚本放在附録。"
        ),
    )
    d = json.loads(p.read_text(encoding="utf-8"))
    got = [r for r in d["records"] if r["kind"] in TEXT_KINDS]
    got_c = sum(len(r["text"]) for r in got)
    print(f"落盘自检：正文 {len(got)} 段 / {got_c} 字  差 {got_c - body_c:+d}")
    assert len(got) == len(body) and got_c == body_c
    assert collections.Counter((r["kind"], r["text"]) for r in got) == collections.Counter(
        (r["kind"], r["text"]) for r in body
    ), "落盘后正文集合变化"
    gn = sum(1 for r in got if r["speaker"])
    print(f"落盘有名 {gn} 段（{gn/len(got):.1%}）")
    print("落盘正文与原书逐条对应 ✓")
    print(f"stats（emit 只统计正文）：{d['stats']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
