#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Emit the delivery note: what the reader actually gets and how to open it.

The proofreading list (`make_review_list.py`) answers "what should I check"; this
answers "what did we ship, where is it, and what is knowingly wrong". All numbers
come from the published library on disk and from `进度总表.json`, so the note
cannot claim a book that failed to publish.
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
LIBRARY = Path("F:/Galgame/Calibre")

# Books whose remaining defect a reader will notice; kept in one place.
OPEN_ISSUES = [
    ("022-Chaos;Child", "字形表由 OCR 反查，已用语料 LM 纠正 13.78% 的字（bigram 覆盖率 0.90→0.95），残约 0.6% 生僻字偶错（青↔邮 这类）；另香月／乃乃线尾部仍有少量日文乱码未清。通读无碍，但不是出版级校对过的文本"),
    ("069-9 Nine", "只有日文原文（中文在 Enigma 壳内，取不到）"),
    ("087-Angel Beats", "说话人 82%，连续对白换人处可能残留上一个名字"),
    ("090-Nanairo", "说话人 68%（引擎只下发这么多名字记录）"),
    ("080-Kira Kira", "说话人 90%，余下是引擎确实没下发名字的行"),
    ("059/060/98001", "NScripter 无 name 字段，靠「」归属，书上不显示人名（作品结构决定）"),
    ("020 Remember 11", "未出书：原压缩包里 mac.afs 就是 0 字节，需换源"),
    ("061 Ayakashibito", "未出书：ShiinaRio WARC 算法已全部对齐，但磁盘上的 WAR 数据与算法不符"),
    ("085 Ef", "未出书：Amano 壳已脱壳，差最后一段 RC4 seed"),
    ("106 / 036 / 033 / 45001-3", "繁体中文（原作官方繁中或汉化组繁体版），不是缺陷"),
]


def main() -> int:
    rows = json.loads((DATA / "进度总表.json").read_text(encoding="utf-8"))
    audit = {r["root"]: r for r in json.loads((DATA / "中文审计.json").read_text(encoding="utf-8"))}

    epubs = sorted(LIBRARY.rglob("*.epub")) if LIBRARY.exists() else []
    per_folder = Counter(p.parent.parent.name for p in epubs)
    sizes = sum(p.stat().st_size for p in epubs)

    extracted = [r for r in rows if r["extracted"]]
    zh = [r for r in extracted if r["chinese"]]
    structured = [r for r in extracted if r["structure"] != "平铺"]

    # Chinese characters: take the per-title figure from the status table (it
    # already picks the richest record for each row), not from the audit, whose
    # keys are files and would silently pick a shorter variant such as `-tree`.
    zh_chars = sum(r["chars"] for r in zh)

    lines = [
        "# 交付说明",
        "",
        "> 由 `tools/make_delivery_note.py` 从磁盘实测生成；重新生成即可刷新。",
        "",
        "## 一、东西在哪",
        "",
        f"- 成品库：`{LIBRARY}` —— **{len(epubs)} 本 EPUB**，合计 {sizes / 1048576:.1f} MiB，每本带一个 `metadata.opf` 旁车文件。",
        "- 原始包：`F:\\Galgame\\*.rar|7z`（174 GiB，别删）。",
        "- 已解包游戏：`F:\\Galgame\\_extract\\<行号>-<标题>\\`（209 GiB）。",
        "- 记录（书的数据源，JSON）：`data\\nitro_records\\` —— **{} 个文件**，含平铺本、结构本、路线本与修名本。".format(
            len(list((DATA / "nitro_records").glob("*.json")))
        ),
        "",
        "## 二、导入 Calibre",
        "",
        "1. Calibre → `添加书籍` → `从文件夹添加` → 选 `F:\\Galgame\\Calibre`，勾选**包含子文件夹**。",
        "2. 文件夹名（剧情向-知名 / 中二向-小众 …）会成为标签；`metadata.opf` 里另带 `dc:subject`，",
        "   即使标签被忽略，分类也能从 OPF 读回。",
        "3. 同一个游戏可能有多本：`<书>`（平铺全量）、`<书>-tree`（树/章重排）、`<书>-<路线>`（单线）。",
        "   **优先读 `-tree` / `-story`**；平铺本留作查证。",
        "",
        "## 三、数量",
        "",
        "| 项 | 数值 |",
        "|---|---|",
        f"| 计划书目 | {len(rows)} 部 |",
        f"| 已抽出文本 | **{len(extracted)} 部** |",
        f"| 其中中文（熟肉） | **{len(zh)} 部** |",
        f"| 已出 EPUB | **{len(epubs)} 个文件** |",
        f"| 剧情结构已整理 | **{len(structured)} 部** |",
        f"| 中文正文 | **{zh_chars:,} 字** |",
        "",
        "按分类：",
        "",
        "| 分类 | 本数 |",
        "|---|---:|",
    ]
    for folder, n in sorted(per_folder.items(), key=lambda kv: -kv[1]):
        lines.append(f"| {folder} | {n} |")

    lines += ["", "## 四、已知问题（读之前先看这里）", "", "| 书 | 问题 |", "|---|---|"]
    lines += [f"| {a} | {b} |" for a, b in OPEN_ISSUES]

    # 简繁分布：读者打开前就该知道手上这本是简体还是繁体。
    style_count = Counter(a.get("script", "?") for a in audit.values() if a.get("tag") == "熟肉")
    trad = sorted({k.split("-")[0] for k, a in audit.items() if a.get("tag") == "熟肉" and a.get("script") == "繁"})
    lines += [
        "",
        "### 简繁分布",
        "",
        f"熟肉记录里 **简体 {style_count.get('简', 0)} 份 / 繁体 {style_count.get('繁', 0)} 份**"
        f"（繁体的标题：{'、'.join(trad) if trad else '无'}）。繁体不是缺陷——那是原作的官方繁体本地化或汉化组的繁体版，"
        "按「只有中文算熟肉」的口径一视同仁；只是你若只读简体，可以先跳过这几本。",
    ]

    lines += [
        "",
        "## 五、复现与门禁",
        "",
        "```powershell",
        "cd D:\\github\\vn-reading\\tools; $env:PYTHONIOENCODING='utf-8'",
        "python status_table.py        # 逐部明细 → data\\进度总表.json",
        "python audit_chinese.py       # 中文审计 → data\\中文审计.json",
        "python ci_text.py             # 文本硬错误门禁",
        "python validate_epub.py       # EPUB 结构校验",
        "python make_review_list.py    # 生成人工校对清单",
        "python publish.py             # 重建整个库",
        "```",
        "",
        "全部命令都应在无硬错误的前提下收工；`audit_chinese.py` 对熟肉书要求汉字占比 ≥0.60、",
        "且中文章节占比 ≥0.60、半角假名密度 <1%（防止 CP932 被当 GBK 解出的假中文）。",
        "",
        "## 六、多人协作留下的东西",
        "",
        "- `data\\engine_trials\\*.json`：每个引擎包/每路结构工作的结项报告，失败的都带字节级证据。",
        "- `data\\剧情结构_*.md`：每部结构整理的判定依据与**存疑清单**（判不准的地方都写在那儿）。",
        "- `data\\校对送检清单.md`：人工校对那一层的入口，按优先级排好了。",
        "",
    ]
    out = DATA / "交付说明.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"-> {out}  {len(epubs)} 本 / {len(extracted)} 部 / 中文 {len(zh)} 部")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

