#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Rebuild `050-428 Shibuya Scramble` as a protagonist × chapter book.

The flat book already carries the scene table: 94 `section` records named after
the script's own scene entries — `k01a`, `a03b`, `m07a`, `o05a`, `f09b`, `j09a`,
`t09a`, plus the specials `s01a`, `c01a`, `e01a`, `epi`, `epi_b`, `inbou`,
`arasuji`, `sub`, `tip`. Those names are the structure; nothing has to be
guessed about *where* a scene starts.

What the names encode
---------------------
    <letter><NN><half>
    letter  protagonist   k=加納 a=亜智 m=マリア o=大沢 f=御法川 j=ジャック t=建野
    NN      the hour block, 1 = 10:00-11:00 … 9 = 18:00-19:00
    half    a / b, the two script files of one chapter (b continues a)

The hour reading is confirmed four ways:
  * `k01a` opens on `午前９時５８分`, `a01a` on `午前１０時`; `k09a` runs to
    `午後６時５９分` — chapter N really is the N-th hour from 10:00.
  * every protagonist's chapter numbers are contiguous, and the missing ones
    are exactly the hours the published walkthrough does not give them
    (大沢 2-8, マリア 2-7, 御法川 2-9, ジャック/建野 9 only).
  * the game's own scenario-jump menu lists the chapters in the same order.
  * 428 has 9 hour blocks (10:00-11:00 … 18:00-19:00) plus the final chapter.

So: `part` = protagonist, `section` = chapter (= hour block), and each chapter
is printed as `a` then `b`. Records are only moved and re-labelled; the
narration strings are a multiset-identical copy of the flat book, verified
before writing.
"""
from __future__ import annotations

import collections
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from emit import write_book  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
ORIG = DATA / "nitro_records" / "050-428 Shibuya Scramble.json"
ROOT = "050-428 Shibuya Scramble-story"

ROUTE = re.compile(r"^([kamofjt])(\d\d)([ab])$")

PARTS = [
    ("k", "第1部　加納慎也（渋谷署 刑事）"),
    ("a", "第2部　遠藤亜智（チンピラ）"),
    ("m", "第3部　大沢マリア（記憶を失った少女・「タマ」）"),
    ("o", "第4部　大沢賢治（ウーア・ウイルス研究者）"),
    ("f", "第5部　御法川実（フリーライター）"),
    ("j", "第6部　ジャック・スタンリー（米国大使館 保安課）"),
    ("t", "第7部　建野京三（刑事）"),
]

# Bonus scenarios, in the order the game unlocks them (per the published
# walkthrough): カナン編 needs the true end, 鈴音編 the normal end + 50 bad
# ends, エコ吉編 both of those, 陰謀編 everything.
BONUS = [
    ("c01a", "カナン編", "真END（NEVER ENDS）后开放"),
    ("s01a", "鈴音編", "通常END + BAD END 50 个后开放"),
    ("e01a", "エコ吉編", "读完カナン編与鈴音編后，从本篇特定 TIP 跳入"),
    ("inbou", "陰謀編", "全 22 个特别篇 + 85 个 BAD END 后开放"),
]
FINAL = [("epi", "终章 A（epi）"), ("epi_b", "终章 B（epi_b）")]
DOCS = [("arasuji", "あらすじ（官方逐章梗概，37 条）"),
        ("sub", "人物介绍（sub）"),
        ("tip", "TIPS 用語集（tip）")]
EMPTY = {"initialize_def", "common", "debug_init"}


def hour(n: int) -> str:
    return f"{9 + n}:00–{10 + n}:00"


def split(records: list[dict]) -> tuple[list[str], dict[str, list[dict]]]:
    order: list[str] = []
    body: dict[str, list[dict]] = {}
    cur = None
    for r in records:
        if r["kind"] == "section":
            cur = r["text"]
            order.append(cur)
            body[cur] = []
        elif cur is not None:
            body[cur].append(r)
        else:
            raise SystemExit(f"record before any section: {r}")
    return order, body


def main() -> int:
    d = json.loads(ORIG.read_text(encoding="utf-8"))
    recs = d["records"]
    order, body = split(recs)
    print(f"原记录 {len(recs)} 段，{len(order)} 个场景条目")

    seen = set(order)
    for need in (
        [n for n, _, _ in BONUS] + [n for n, _ in FINAL] + [n for n, _ in DOCS] + sorted(EMPTY)
    ):
        if need not in seen:
            raise SystemExit(f"缺少场景条目 {need!r}")
    routes: dict[str, dict[int, dict[str, list[dict]]]] = collections.defaultdict(dict)
    for name in order:
        m = ROUTE.match(name)
        if not m:
            continue
        letter, num, half = m.group(1), int(m.group(2)), m.group(3)
        routes[letter].setdefault(num, {})[half] = body[name]
    unknown = [n for n in order if not ROUTE.match(n) and n not in seen - set(order)]
    accounted = (
        set(EMPTY)
        | {n for n, _, _ in BONUS}
        | {n for n, _ in FINAL}
        | {n for n, _ in DOCS}
    )
    leftover = [n for n in order if not ROUTE.match(n) and n not in accounted]
    if leftover:
        raise SystemExit(f"未归类的场景条目: {leftover}")

    out: list[dict] = []
    stats: list[tuple[str, int, int]] = []

    def emit_chapter(label: str, name: str, payload: list[dict]) -> None:
        n = len(payload)
        c = sum(len(r["text"]) for r in payload)
        out.append({"kind": "section", "speaker": "", "text": f"{name}　（脚本 {label}）"})
        out.extend(payload)
        out.append({"kind": "pagebreak", "speaker": "", "text": ""})
        stats.append((label, n, c))

    for letter, title in PARTS:
        if letter not in routes:
            raise SystemExit(f"{letter}: 无章节")
        out.append({"kind": "part", "speaker": "", "text": title})
        for num in sorted(routes[letter]):
            halves = routes[letter][num]
            for half in ("a", "b"):
                if half not in halves:
                    continue
                label = f"{letter}{num:02d}{half}"
                name = f"第{num}章　{hour(num)}" + ("　后篇" if half == "b" else "")
                emit_chapter(label, name, halves[half])
        # 每个主角收尾都记录一下自己的章号，方便对照时间表
        have = ",".join(f"第{n}章" for n in sorted(routes[letter]))
        out.append(
            {
                "kind": "section",
                "speaker": "",
                "text": f"※ {title.split('　')[-1]} 篇时间线：{have}（共 {len(routes[letter])} 章）",
            }
        )

    out.append({"kind": "part", "speaker": "", "text": "第8部　番外篇（ボーナスシナリオ）"})
    for label, name, how in BONUS:
        out.append({"kind": "section", "speaker": "", "text": f"{name}　（脚本 {label}；开启条件：{how}）"})
        out.extend(body[label])
        out.append({"kind": "pagebreak", "speaker": "", "text": ""})
        stats.append((label, len(body[label]), sum(len(r["text"]) for r in body[label])))

    out.append({"kind": "part", "speaker": "", "text": "第9部　终章"})
    for label, name in FINAL:
        out.append({"kind": "section", "speaker": "", "text": f"{name}　（脚本 {label}）"})
        out.extend(body[label])
        out.append({"kind": "pagebreak", "speaker": "", "text": ""})
        stats.append((label, len(body[label]), sum(len(r["text"]) for r in body[label])))

    out.append({"kind": "part", "speaker": "", "text": "附录　官方梗概・人物・TIPS"})
    for label, name in DOCS:
        out.append({"kind": "section", "speaker": "", "text": f"{name}"})
        out.extend(body[label])
        out.append({"kind": "pagebreak", "speaker": "", "text": ""})
        stats.append((label, len(body[label]), sum(len(r["text"]) for r in body[label])))

    dropped = [n for n in order if n in EMPTY]
    print(f"空场景条目（0 段正文，未写入）: {dropped}")

    body_kinds = {"narration", "speech", "text", "choice"}
    orig_body = [r for r in recs if r["kind"] in body_kinds]
    new_body = [r for r in out if r["kind"] in body_kinds]
    print(f"\n正文 原 {len(orig_body)} 段 / {sum(len(r['text']) for r in orig_body)} 字")
    print(f"正文 新 {len(new_body)} 段 / {sum(len(r['text']) for r in new_body)} 字")
    if collections.Counter((r["kind"], r["text"]) for r in orig_body) != collections.Counter(
        (r["kind"], r["text"]) for r in new_body
    ):
        raise SystemExit("正文集合与原书不一致，拒绝写盘")

    for label, n, c in stats:
        print(f"  {label:<10} {n:>5} 段 {c:>7} 字")

    p = write_book(
        root=ROOT,
        records=out,
        file="shibuya_desktop_data_core.wad!script/to.sns64",
        codec="utf-8",
        engine="chunsoft-agar+sns",
        tag="生肉",
        title="428 渋谷スクランブル（主角×章节重排）",
        note=(
            "从平铺本重排：部=主角，节=章（=时间段）。"
            "脚本自带场景表 k01a..t09a 的字母=主角、数字=时间段序号、a/b=同一章的两个脚本文件。"
            "正文逐条搬移、一字未删；只新增/替换 part・section・pagebreak 标记。"
        ),
    )
    dd = json.loads(p.read_text(encoding="utf-8"))
    new2 = [r for r in dd["records"] if r["kind"] in body_kinds]
    print(f"落盘自检：正文 {len(new2)} 段 / {sum(len(r['text']) for r in new2)} 字  "
          f"差 {sum(len(r['text']) for r in new2) - sum(len(r['text']) for r in orig_body):+d}")
    assert collections.Counter((r["kind"], r["text"]) for r in new2) == collections.Counter(
        (r["kind"], r["text"]) for r in orig_body
    )
    print("正文逐条与原书一致 ✓")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
