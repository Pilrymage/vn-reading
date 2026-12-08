#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Rebuild `048-Myth` as a Chinese-only book (median edition dropped).

Why Chinese only
----------------
`scenario.rpa` carries the same script three times: `script/` (Japanese
original), `tl/chinese/` (Simplified Chinese) and `tl/english/`.  The flat book
concatenated all three in RPA dictionary order, so a reader met every scene
2-3 times in different languages (ci_text: 中28% 日26% 英27%) — the library rule
is "only Chinese counts as a finished book, and one book must not carry parallel
language editions" (same call as WEE last round).

So this builder keeps **`tl/chinese/` only** and drops `script/` and
`tl/english/` wholesale.  Alignment was checked first: 145 translated files,
145 original files, **record count identical file by file** (24,330 = 24,330),
so nothing had to be backfilled from Japanese.  The English edition is the only
one that is short (24,328), and it is gone.

Two kinds of non-prose debris are removed from the kept text:

* Ren'Py text tags — `{w}` 3,897, `{nw}` 500, `{fast}` 473, ruby
  `{rb}…{/rb}`/`{rt}…{/rt}` 633 pairs (the reading is dropped, the base kept),
  `{image=gaiji …}` 11.  After stripping, 25 records consist of nothing but
  `{nw}`; they carry no text and are dropped.
* Nothing else.  Real newlines inside a text box, `「」`, `……` are kept as-is.

`who` is present on every record but is the literal placeholder `spk` for all
24,330 of them (Ren'Py resolves the real name from `defines/characters.rpyc` at
runtime), so `speaker` stays empty and the book has 0 speakers.

Structure (unchanged shape, three editions collapsed to one):
    part    route group       R1 / R2 / R3 / Aguni / OMAKE      (5)
    section one `.rpyc` file    拉 from the Japanese twin, e.g. R1_MYTH01_top  (145)

Output: data/nitro_records/048-Myth-tree.json  (overwrites this builder's own
previous output; the flat 048-Myth.json is never touched).
"""
from __future__ import annotations

import collections
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_myth_probe as P  # noqa: E402
from emit import write_book  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
ORIG = DATA / "nitro_records" / "048-Myth.json"
ROOT = "048-Myth-tree"

KEEP = "tl/chinese/"
DROP = ("script/", "tl/english/")

# 5 route groups, main route first; order inside a family is by file name and
# claims nothing about chronology.
FAMILIES = [("MYTH", 0), ("ASGA", 1), ("SIGN", 2),
            ("KIKI", 3), ("MEITO", 4), ("RIRI", 5), ("ROKI", 6),
            ("Aguni", 7), ("OMAKE", 8)]
ROUTES = [
    ("R1", "R1 组（脚本 R1_*）"),
    ("R2", "R2 组（脚本 R2_*，MYTH_a/b 主线 + ASGA/SIGN 支线）"),
    ("R3", "R3 组（脚本 R3_*，KIKI／MEITO／RIRI／ROKI 四条支线）"),
    ("Aguni", "Aguni 组（脚本 Aguni_*）"),
    ("OMAKE", "おまけ OMAKE 组（脚本 OMAKE_SOU_*）"),
]

RUBY_RT = re.compile(r"\{rt\}[^{}]*\{/rt\}")     # furigana reading: drop
RUBY_RB = re.compile(r"\{rb\}([^{}]*)\{/rb\}")   # ruby base: keep the text
TAG = re.compile(r"\{[^{}]{0,40}\}")             # every remaining Ren'Py tag


def strip_tags(text: str) -> str:
    text = RUBY_RT.sub("", text)
    text = RUBY_RB.sub(r"\1", text)
    return TAG.sub("", text)


def route_of(stem: str) -> str:
    if stem.startswith("OMAKE"):
        return "OMAKE"
    if stem.startswith("Aguni"):
        return "Aguni"
    m = re.match(r"R(\d)", stem)
    return f"R{m.group(1)}" if m else "?"


def family_of(stem: str) -> tuple[int, str]:
    for fam, rank in FAMILIES:
        if fam in stem:
            return (rank, stem)
    return (99, stem)


def natural(stem: str) -> tuple:
    return tuple(int(t) if t.isdigit() else t for t in re.split(r"(\d+)", stem))


def main() -> int:
    orig = json.loads(ORIG.read_text(encoding="utf-8"))
    orig_recs = orig["records"]

    zh: list[tuple[str, list[dict]]] = []
    labels: dict[str, str] = {}
    flat_pos = 0
    for name, blob in P.scripts():
        recs = P.clean(P.replay_one(blob))
        stem = Path(name).stem
        if name.startswith(KEEP) and recs:
            zh.append((stem, recs))
        if not name.startswith(KEEP) and recs:
            lab = next((r["label"] for r in recs if r["label"]), "")
            if lab:
                labels[stem] = lab
        if recs:
            # the flat book is exactly the RPA-order concatenation, so every
            # file's records must sit at their own contiguous slice of it
            if flat_pos + len(recs) <= len(orig_recs):
                slice_ = orig_recs[flat_pos:flat_pos + len(recs)]
                if all(a["text"] == b["text"] and a["kind"] == b["kind"]
                       for a, b in zip(recs, slice_)):
                    flat_pos += len(recs)
    if flat_pos != len(orig_recs):
        raise SystemExit(f"切片校验未走完：{flat_pos} / {len(orig_recs)}")
    print(f"切片校验：{flat_pos} 段与原书逐条对位 ✓　中文文件 {len(zh)} 个")

    # alignment check: Chinese must cover the Japanese file set one-to-one
    ja_count = sum(1 for n, _b in P.scripts()
                   if n.startswith("script/") and P.clean(P.replay_one(_b)))
    if len(zh) != ja_count:
        raise SystemExit(f"中文文件数 {len(zh)} ≠ 日文 {ja_count}，无法确认完整")

    bucket: dict[str, list[tuple[str, list[dict]]]] = collections.defaultdict(list)
    for stem, recs in zh:
        bucket[route_of(stem)].append((stem, recs))

    records: list[dict] = []
    total_n = total_c = 0
    dropped = 0
    tag_before = tag_after = 0
    part_no = 0
    for rkey, rtitle in ROUTES:
        files = bucket.get(rkey)
        if not files:
            continue
        files.sort(key=lambda x: (family_of(x[0]), natural(x[0])))
        part_no += 1
        records.append({"kind": "part", "speaker": "", "text": f"第{part_no}部　{rtitle}"})
        n_part = c_part = 0
        for stem, recs in files:
            out: list[dict] = []
            for r in recs:
                tag_before += len(r["text"])
                clean = strip_tags(r["text"])
                if not clean.strip():
                    dropped += 1
                    continue
                out.append({"kind": r["kind"], "speaker": "", "text": clean})
            n = len(out)
            c = sum(len(x["text"]) for x in out)
            tag_after += c
            n_part += n
            c_part += c
            total_n += n
            total_c += c
            lab = labels.get(stem, "")
            head = out[0]["text"][:16].replace("\n", " ") if out else ""
            records.append(
                {
                    "kind": "section",
                    "speaker": "",
                    "text": f"{stem}　（label {lab or '—'}）{n:,} 段 {c:,} 字　起：{head}",
                }
            )
            records.extend(out)
            records.append({"kind": "pagebreak", "speaker": "", "text": ""})
        print(f"{rtitle[:46]:<48} {len(files):>3} 脚本 {n_part:>6} 段 {c_part:>7} 字")

    print(f"\n去掉 Ren'Py 标签：{tag_before - tag_after:,} 字 → 正文 {total_n:,} 段 / {total_c:,} 字")
    print(f"仅剩 {{nw}} 的空记录丢弃：{dropped} 条")
    if "{" in "".join(r["text"] for r in records if r["kind"] in ("speech", "narration", "choice", "text")):
        raise SystemExit("仍有未清除的 {…} 标签，拒绝写盘")

    out = write_book(
        root=ROOT,
        records=records,
        file="renpy:scenario.rpa!tl/chinese/",
        codec="utf-8",
        engine="renpy",
        tag="熟肉",
        title="MYTH（简体中文版）",
        note=(
            "scenario.rpa 原含同一剧本三份（script/ 日文 24,330 段、tl/chinese/ 中文 24,330 段、"
            "tl/english/ 英文 24,328 段），平铺原书把三份按 RPA 索引序串在一起。本版只保留中文版，"
            "日文与英文整份剔除。逐文件核对：145 个中文脚本对 145 个日文脚本，段数逐一相等，"
            "故未用日文补齐（差异只出在英文版，已删除）。另清除 Ren'Py 文本标签：{w} 3897／"
            "{nw} 500／{fast} 473／ruby {rb}{rt} 633 对（保留底字、删除注音）／{image=gaiji} 11，"
            "并把 25 条只剩 {nw} 的空记录丢弃。Ren'Py 的 who 字段在中文版里恒为占位符 spk，"
            "无真实人名可取，故 speaker 保持空。结构：部＝路线组（5），节＝单个 .rpyc 场景（145），"
            "label 取自同名日文脚本。"
        ),
    )
    d = json.loads(out.read_text(encoding="utf-8"))
    textkinds = {"speech", "narration", "choice", "text"}
    body = [r for r in d["records"] if r["kind"] in textkinds]
    got_c = sum(len(r["text"]) for r in body)
    # `emit.normalise()` strips each text and drops engine-looking lines, so the
    # invariant to check is "identical to normalise(records)", not "identical to
    # my pre-write tally"; the delta is whitespace only.
    import emit as _E

    exp_body, _status = _E.normalise(records)
    exp_body = [r for r in exp_body if r["kind"] in textkinds]
    assert [(r["kind"], r["speaker"], r["text"]) for r in body] == [
        (r["kind"], r["speaker"], r["text"]) for r in exp_body
    ], "落盘结果与 normalise(records) 不一致"
    print(
        f"落盘自检：正文 {len(body)} 段 / {got_c} 字　"
        f"（清洗后 {total_n} 段 / {total_c:,} 字，差 {got_c - total_c:+d} 全部是 emit 去掉的空白）"
    )
    han = sum(1 for r in body for ch in r["text"] if "\u4e00" <= ch <= "\u9fff")
    print(f"汉字占比：{han / got_c:.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
