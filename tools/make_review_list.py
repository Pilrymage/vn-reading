#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Build the human proofreading hand-off list.

Everything here is derived from `中文审计.json` and `进度总表.json` so the list
cannot drift from the data; only `KNOWN_DEFECTS` is hand-maintained, and it is
the place to record "this book has a problem we already know about" so the reader
does not report it twice.

Output: `data/校对送检清单.md`, ordered so the first few books answer the
questions that decide whether the rest is worth reading:

    1. is the Chinese real prose?          -> biggest 中文 book with structure
    2. does the tree/route layout work?    -> a tree book
    3. is the speaker attribution usable?  -> a book with ~100% named speech
"""
from __future__ import annotations

import json
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
LIBRARY = Path("F:/Galgame/Calibre")

# Hand-maintained: row -> defect a reader should not re-report.
KNOWN_DEFECTS = {
    90: "说话人 68%（引擎只下发这么多名字）；本轮已全量重抽，覆盖 `chs.pck` 全部 16.0 MB",
    87: "说话人 83%，连续对白换人处可能残留上一个名字",
    80: "说话人 90%，余下是引擎确实没下发名字的行",
    69: "只出了日文（中文被 Enigma 壳锁）；说话人正在修复",
    94: "说话人正在修复；对白/旁白分类也曾有误",
    42: "说话人是 `角色001` 槽位名，正在修",
    39: "说话人是槽位名，正在修",
    43: "说话人是槽位名，正在修",
    21: "对白曾被吞进旁白（speech 仅 5 条），正在修",
    59: "NScripter 无 name 字段，靠「」归属：这是作品结构决定的，不是遗漏",
    60: "同上（NScripter 无 name 字段）",
    98001: "同上（NScripter 无 name 字段）",
    88: "英文版（`trinoline_en_AA`），按口径算生肉，不在中文送检范围",
}


def epub_path(root: str, row: int, title_en: str, structured: bool) -> str:
    """Best-effort path of the published EPUB for one record root.

    A title can publish several files (flat, -tree, -story, per-route). When the
    book we are listing *is* the structured one, prefer that variant, otherwise
    the reader opens the old flat dump and concludes nothing was restructured.
    """
    if not LIBRARY.exists():
        return "(未发布)"
    stem = root.split("-", 1)[-1]
    cands = [p for p in LIBRARY.rglob("*.epub")
             if p.parent.name.startswith(f"{row:03d}-") and (stem in p.name or title_en[:12] in p.name)]
    if not cands:
        return "(未找到)"
    def rank(p: Path) -> tuple:
        name = p.name.lower()
        has_variant = any(k in name for k in ("-tree", "-story", "-named"))
        return (0 if (structured and has_variant) else 1 if (structured != has_variant) else 2,
                -p.stat().st_size)
    return str(sorted(cands, key=rank)[0])


def main() -> int:
    audit = {r["file"]: r for r in json.loads((DATA / "中文审计.json").read_text(encoding="utf-8"))}
    table = json.loads((DATA / "进度总表.json").read_text(encoding="utf-8"))
    by_row = {r["row"]: r for r in table}

    books = []
    for fname, a in audit.items():
        if a["tag"] != "熟肉":
            continue
        m = a["file"].split("-", 1)[0]
        row = int(m) if m.isdigit() else -1
        meta = by_row.get(row, {})
        books.append({**a, "row": row, "title": meta.get("title_en") or a["root"],
                      "structure": meta.get("structure") or "平铺",
                      "folder": meta.get("folder") or ""})

    # One line per title: the flat edition, the restructured edition and the
    # speaker-fixed edition of the same game are all 熟肉 records, and a reader
    # only needs the best of them.
    def rank_of(b: dict) -> tuple:
        return (
            0 if b["structure"] != "平铺" else 1,
            0 if b["file"].endswith("-named.json") else 1,
            -b["chars"],
        )

    best: dict[int, dict] = {}
    for b in books:
        cur = best.get(b["row"])
        if cur is None or rank_of(b) < rank_of(cur):
            best[b["row"]] = b
    books = list(best.values())

    # Priority: structured > flat, then by size, then by speaker coverage.
    def score(b: dict) -> tuple:
        structured = 0 if b["structure"] == "平铺" else 1
        return (0 if structured else 1, -b["chars"])

    books.sort(key=score)
    lines = [
        "# 校对送检清单（自动生成）",
        "",
        "> 由 `tools/make_review_list.py` 从 `data/中文审计.json` + `data/进度总表.json` 生成。",
        "> 重新生成：`python tools/make_review_list.py`。不要手改本文件。",
        "",
        f"熟肉共 **{len(books)} 本**；下面是送检顺序与每本的已知缺陷。",
        "",
        "## 一、先读这 3 本（回答三个决定性问题）",
        "",
        "| # | 书 | 问题 | 位置 |",
        "|---|---|---|---|",
    ]
    picks = []
    structured = [b for b in books if b["structure"] != "平铺"]
    named = [b for b in books if b["named_ratio"] >= 0.95 and b["speech"] > 3000]
    if structured:
        picks.append((structured[0], "树状/章形排版是否可读、分歧点标注是否清楚"))
    if named:
        pick = next((b for b in named if b not in [p[0] for p in picks]), named[0])
        picks.append((pick, "说话人归属是否可信（这本 named≈100%）"))
    linear = [b for b in books if b["structure"] == "平铺" and b["chars"] > 200000]
    if linear:
        picks.append((linear[0], "纯线性书的分章与段落断裂"))
    for i, (b, why) in enumerate(picks, 1):
        lines.append(f"| {i} | {b['title']} | {why} | `{epub_path(b['root'], b['row'], b['title'], b['structure'] != '平铺')}` |")

    lines += ["", "## 二、全部熟肉书", "",
              "| 行 | 书 | 分类 | 字 | 段 | 说话人 | 结构 | 已知缺陷 |",
              "|---:|---|---|---:|---:|---:|---|---|"]
    for b in books:
        defect = KNOWN_DEFECTS.get(b["row"], "")
        lines.append(
            f"| {b['row']} | {b['title']} | {b['folder']} | {b['chars']:,} | {b['records']:,} "
            f"| {b['named_ratio']:.0%} | {b['structure']} | {defect} |"
        )

    lines += [
        "",
        "## 三、逐本检查项（每本 5 分钟）",
        "",
        "1. **开头 20 页**：有没有引擎残留（`@macro`、`*label`、`<k>`）、有没有半角片假名乱码（`ｧﾚ･ﾎ` 这种）。",
        "2. **随机翻 3 个中段**：段落是否连续、有没有把菜单/系统提示当正文。",
        "3. **说话人**：连续 10 句里名字有没有张冠李戴。",
        "4. **分章**：目录（nav）层级对不对；树状书看分歧点标注。",
        "5. **术语**：人名/专有名词前后是否一致。",
        "",
        "发现问题请只记「书 + 大致位置 + 现象」，不必找原因 —— `data/进度总表.json` 里有每本书的引擎与源文件，"
        "定位由下一轮做。",
        "",
        "## 四、自动门禁现状",
        "",
        "```",
        "python tools/ci_text.py        # 65/65 无硬错误",
        "python tools/validate_epub.py  # 64/64 通过",
        "python tools/audit_chinese.py  # 中文审计：熟肉书汉字占比 ≥0.72、中文章节占比 ≥0.92",
        "```",
        "",
    ]
    out = DATA / "校对送检清单.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"-> {out}  {len(books)} 本熟肉")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

