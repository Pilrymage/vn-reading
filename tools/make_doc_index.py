#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Generate `data/索引.md`: one table of every hand-off document.

After five waves of parallel work the `data/` folder holds 60+ markdown files
written by different agents, and the next reader has no way to tell which are
current, which are history, and which one answers their question. This scans the
folder, pulls the first heading and the first explanatory line out of each file,
and groups them:

    交付 / 总览   what to read first, and what the reader actually gets
    剧情结构      5x per-title structure decisions (the "why" behind -tree books)
    引擎技术      per-engine format findings and blocker evidence
    规范 / 历史    rules that must be obeyed, and snapshots that are superseded

A file that starts with a ⚠️ obsolete banner is listed under 历史 automatically.
"""
from __future__ import annotations

import re
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"

GROUPS = [
    ("交付与总览", ("交付说明", "进度总汇", "校对送检清单", "校对清单", "成品清单", "分类与Calibre", "CI结论")),
    ("剧情结构（每部一章）", ("剧情结构_",)),
    ("引擎技术", ("引擎", "CatSystem2", "KiriKiri", "Nitro+", "内容解密")),
    ("规范", ("树状编书规范", "引擎攻坚任务书", "待确认备注", "月姬五线对齐", "tsukihime_walkthrough", "校对修正记录")),
]


def summarise(path: Path) -> tuple[str, str, bool]:
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = [ln.strip() for ln in text.splitlines()]
    obsolete = any("已过时" in ln for ln in lines[:4])
    title = next((ln.lstrip("# ").strip() for ln in lines if ln.startswith("#")), path.stem)
    body = ""
    for ln in lines:
        if not ln or ln[0] in "#>|`-*=":
            continue
        if len(ln) < 8 or not re.search(r"[\u4e00-\u9fff]", ln):
            continue
        body = ln
        break
    body = re.sub(r"\s+", " ", body)[:90]
    return title, body, obsolete


def main() -> int:
    files = sorted(DATA.glob("*.md"))
    entries = []
    for p in files:
        if p.name == "索引.md":
            continue
        title, body, obsolete = summarise(p)
        entries.append({"path": p, "title": title, "body": body, "obsolete": obsolete})

    assigned: set[str] = set()
    sections: list[tuple[str, list[dict]]] = []
    for name, prefixes in GROUPS:
        picked = [e for e in entries if e["path"].name.startswith(prefixes) and e["path"].name not in assigned]
        for e in picked:
            assigned.add(e["path"].name)
        if picked:
            sections.append((name, picked))
    rest = [e for e in entries if e["path"].name not in assigned and not e["obsolete"]]
    if rest:
        sections.append(("其它", rest))
    obsolete = [e for e in entries if e["obsolete"]]
    if obsolete:
        sections.append(("历史快照（已过时，别再照着做）", obsolete))

    out = [
        "# 文档索引",
        "",
        "> 由 `tools/make_doc_index.py` 自动生成，重新运行即可刷新。",
        f"> 共 {len(entries)} 份文档。**先读 [交付说明.md](交付说明.md) 与 [进度总汇.md](进度总汇.md)**，其余按需查。",
        "",
    ]
    for name, items in sections:
        out.append(f"## {name}")
        out.append("")
        out.append("| 文档 | 内容 |")
        out.append("|---|---|")
        for e in items:
            rel = e["path"].name
            link = f"[{rel}](<{rel}>)" if " " in rel else f"[{rel}]({rel})"
            desc = e["body"] or e["title"]
            out.append(f"| {link} | {desc} |")
        out.append("")

    (DATA / "索引.md").write_text("\n".join(out), encoding="utf-8")
    print(f"-> 索引.md  {len(entries)} 份文档 / {len(sections)} 组")
    for name, items in sections:
        print(f"   {name}: {len(items)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
