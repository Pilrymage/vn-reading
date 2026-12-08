#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Rebuild `099-Majo Koi Nikki` as a speaker-verified multi-route book.

What is (and is not) recoverable from the script
-----------------------------------------------
The CHS patch ships `MAJOKOI_CHS/SCRIPT.SRC` (4,783,272 B) + `TEXT.DAT`.  Unlike
NScripter or Ren'Py, Pal's `SCRIPT.SRC` is **compiled bytecode with no strings**:
there is not one `*label`, not one scene name, not one chapter title in the file
(`REP_LABEL00..23` from `REP.CSV`, the recollection gallery, do not appear as
bytes).  Day cards (`DAY0413..DAY0421`) are *images*, referenced by id from
`FILE.DAT` (32-byte name table from 0x1F0; id 239..247), so the calendar the
player sees is not in the text either.

What the text *does* show, unmistakably, is that the flat stream is laid out in
**long single-heroine blocks**: a 1,000-record window is dominated by one
speaker at 300-420 lines, and consecutive windows agree, with sharp handovers.
Those handovers are what this builder cuts on, and every cut is checked against
the measured speaker histogram of the block it creates (printed, and asserted
against the label in its title).  A published walkthrough (2DFan / seiya-saiga,
see `data/剧情结构_MajoKoi.md`) confirms the same episode set — 恋 / 零＆花音 /
美衣 / 聖 / 崑崙 / 梢 plus a prologue and a true end — and states the episodes
are order-independent, which is exactly what a flat physical layout of blocks
means.

So: **part = one measured heroine block, section = the span between the script's
own selection points** (17 `op 0x06` menus, the only control-flow the text layer
exposes).  No word of prose is added, removed or reordered: the flat book's
40,207 text records are re-emitted in the same order, only part/section markers
are inserted.  Boundaries are ±250 records (the window step); that uncertainty
is recorded in the md, not hidden.

Output: data/nitro_records/099-Majo Koi Nikki-tree.json (new file; the flat
original stays untouched).
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import extract_advhd as A  # noqa: E402
from emit import write_book  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
ORIG = DATA / "nitro_records" / "099-Majo Koi Nikki.json"
ROOT = "099-Majo Koi Nikki-tree"

# (end index exclusive, part title, the heroine the block must be dominated by)
# Ends come from the 1,000-record speaker census; each one is re-checked below.
PARTS: list[tuple[int, str, str]] = [
    (4000, "第1部　序章（プロローグ　主视角：少年／零／爱丽丝）", "少年"),
    (12000, "第2部　学园共通（主视角：拓海　四 heroine 的日常与选项）", "拓海"),
    (16000, "第3部　爱丽丝编 Ⅰ（主视角：爱丽丝　巴拉贡／堀田的插话）", "爱丽丝"),
    (22000, "第4部　爱丽丝编 Ⅱ（主视角：爱丽丝与拓海的双视角）", "爱丽丝"),
    (28000, "第5部　圣编（主视角：圣）", "圣"),
    (30000, "第6部　插话　歌音与杰伯沃基（主视角：歌音／杰伯沃基）", "歌音"),
    (34000, "第7部　美衣编（主视角：美衣）", "美衣"),
    (37500, "第8部　昆仑编（主视角：昆仑）", "昆仑"),
    (39000, "第9部　梢编（主视角：拓海↔梢　先生のエピソード）", "拓海"),
    (-1, "第10部　终章（主视角：杰伯沃基／Alice）", "杰伯沃基"),
]


def main() -> int:
    orig = json.loads(ORIG.read_text(encoding="utf-8"))
    orig_recs = orig["records"]
    built, src, codec, note = A.cmd_099()
    # the shipped flat book carries one `part` record (the book's own title);
    # everything else must match byte for byte.
    flat_body = [r for r in built if r["kind"] != "part"]
    flat_parts = [r for r in built if r["kind"] == "part"]
    orig_body = [r for r in orig_recs if r["kind"] != "part"]
    same = len(flat_body) == len(orig_body) and all(
        a["kind"] == b["kind"] and a["speaker"] == b["speaker"] and a["text"] == b["text"]
        for a, b in zip(flat_body, orig_body)
    )
    if not same:
        raise SystemExit(f"重抽与原记录不一致（{len(flat_body)} vs {len(orig_body)}），拒绝重建")
    print(f"重抽校验：{len(flat_body)} 段  与原书逐条一致 ✓（另有 {len(flat_parts)} 条 part 记录）")

    def stats(recs: list[dict]) -> tuple[int, int]:
        return len(recs), sum(len(r["text"]) for r in recs)

    def top(recs: list[dict], k: int = 4) -> list[tuple[str, int]]:
        c = collections.Counter(r["speaker"] for r in recs if r["kind"] == "speech" and r["speaker"])
        return c.most_common(k)

    records: list[dict] = []
    for p in flat_parts:                      # keep the book's own title page
        records.append({"kind": "part", "speaker": "", "text": p["text"]})

    # selection points: `op 0x06` menus are the only structure the text exposes.
    # A menu emits several consecutive records, so collapse them into clusters
    # and cut *after* each cluster, so the menu stays at the end of its section
    # instead of becoming a section of its own.
    choices = [i for i, r in enumerate(flat_body) if r["kind"] == "choice"]
    clusters: list[tuple[int, int]] = []
    for i in choices:
        if clusters and i == clusters[-1][1] + 1:
            clusters[-1] = (clusters[-1][0], i)
        else:
            clusters.append((i, i))
    print(f"选择点：{len(choices)} 条选择记录，{len(clusters)} 个菜单：{[c[0] for c in clusters]}")

    total_n = total_c = 0
    start = 0
    # a block end that falls within 1,000 records of a menu is snapped onto it,
    # so a menu always terminates the block it belongs to instead of opening the
    # next one with a 30-record stub
    ends: list[int] = []
    for end, _t, _e in PARTS:
        end = len(flat_body) if end < 0 else end
        near = [e + 1 for _s, e in clusters if abs(e + 1 - end) <= 1000]
        if end < len(flat_body) and near:
            end = min(near, key=lambda x: abs(x - end))
        ends.append(end)
    for k, (title, expect) in enumerate([(p[1], p[2]) for p in PARTS]):
        end = ends[k]
        if end > len(flat_body):
            raise SystemExit(f"分块越界：{end} > {len(flat_body)}")
        recs = flat_body[start:end]
        n, chars = stats(recs)
        total_n += n
        total_c += chars
        heads = top(recs)
        if not heads or heads[0][0] != expect:
            raise SystemExit(f"{title} 的主说话人不是 {expect}，实测={heads}，拒绝按该名成章")
        records.append({"kind": "part", "speaker": "", "text": title})
        # sections split the block at its selection points (cut after the menu)
        cuts = [e + 1 for _s, e in clusters if start < e + 1 < end]
        bounds = [start] + cuts + [end]
        seg_no = 0
        for a, b in zip(bounds, bounds[1:]):
            seg_no += 1
            seg = flat_body[a:b]
            sn, sc = stats(seg)
            if not seg:
                continue
            first = next((r for r in seg if r["kind"] in ("speech", "narration", "text")), seg[0])
            tail = "" if seg_no == len(bounds) - 1 else "　→ 块末为选择点"
            label = (
                f"（{seg_no}）段 {a:,}–{b - 1:,}　{sn:,} 段 {sc:,} 字"
                f"　起：{first['text'][:16].replace(chr(10), ' ')}{tail}"
            )
            records.append({"kind": "section", "speaker": "", "text": label})
            records.extend(seg)
            records.append({"kind": "pagebreak", "speaker": "", "text": ""})
        print(f"{title[:34]:<36} {n:>5} 段 {chars:>7} 字  主={heads}  节={seg_no}")
        start = end

    if start != len(flat_body):
        raise SystemExit(f"末尾 {len(flat_body) - start} 段未归类，拒绝写盘")

    body_c = total_c
    orig_c = sum(len(r["text"]) for r in orig_body)
    print(f"\n正文合计 {total_n} 段 / {body_c} 字   原书 {len(orig_body)} 段 / {orig_c} 字")
    if total_n != len(orig_body) or body_c != orig_c:
        raise SystemExit("字数/段数不守恒，拒绝写盘")

    out = write_book(
        root=ROOT,
        records=records,
        file=src,
        codec=codec,
        engine="softpal",
        tag="熟肉",
        title="魔女恋爱日记（魔女こいにっき）· 女主块重排",
        note=(
            note + "；另：原平铺本无结构，本版按 1,000 段窗口的说话人统计切成 10 个单人女主块"
            "（部），块内以脚本自身的 17 个 op 0x06 选择点为节界。"
            "SCRIPT.SRC 是编译字节码、无任何场景名/标签，路线名取自攻略与说话人实测，"
            "边界精度 ±250 段（窗口步长）。正文逐条原序搬移、一字未增删。"
        ),
    )
    d = json.loads(out.read_text(encoding="utf-8"))
    textkinds = {"speech", "narration", "choice", "text"}
    body = [r for r in d["records"] if r["kind"] in textkinds]
    got_c = sum(len(r["text"]) for r in body)
    print(f"落盘自检：正文 {len(body)} 段 / {got_c} 字  差 {got_c - orig_c:+d}")
    assert len(body) == len(orig_body) and got_c == orig_c
    assert collections.Counter((r["kind"], r["speaker"], r["text"]) for r in body) == collections.Counter(
        (r["kind"], r["speaker"], r["text"]) for r in orig_body
    ), "记录集合发生变化"
    print("记录集合与原书逐一对应 ✓")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
