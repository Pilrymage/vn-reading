#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Summarise StoryGraph readiness tiers and EPUB coverage into out/.

Reads (or refreshes) the lint report from tools/lint_graph.py, matches every
EPUB in out/ to its book by package title, and writes:

  out/Tier分级汇总.md   human-readable report
  out/tier_report.json  machine-readable per-book records
  out/tier_report.csv   one row per book
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
import sys
import zipfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

OUT_DIR = REPO_ROOT / "out"
LINT_JSON = REPO_ROOT / "scratch" / "lint_all.json"

# EPUB package title -> book_id, only where titles cannot be matched automatically.
MANUAL = {
    "月姬（攻略路线合订本）": "059-Tsukihime",
    "月姬·爱尔奎特线（True End）": "059-Tsukihime",
}

T0 = "T0:"


def norm(s: str) -> str:
    s = s.lower()
    s = re.sub(r"[\s\u3000（）()「」『』·・:：;；,，.。!！?？\-_—~〜\"'“”‘’\[\]【】/\\]", "", s)
    return s


def run_lint() -> list[dict]:
    cmd = [sys.executable, str(TOOLS_DIR / "lint_graph.py"), "--all", "--json"]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    if not proc.stdout.strip():
        raise SystemExit(f"lint_graph.py failed: {proc.stderr[:2000]}")
    data = json.loads(proc.stdout)
    LINT_JSON.parent.mkdir(parents=True, exist_ok=True)
    LINT_JSON.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return data


def load_lint(refresh: bool) -> list[dict]:
    stale = (not LINT_JSON.exists()
             or LINT_JSON.stat().st_mtime < DEFAULT_DB_PATH.stat().st_mtime)
    if refresh or stale:
        return run_lint()
    return json.loads(LINT_JSON.read_text(encoding="utf-8"))


def epub_title(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        opf = [n for n in z.namelist() if n.endswith(".opf")]
        if not opf:
            return ""
        text = z.read(opf[0]).decode("utf-8", "replace")
    m = re.search(r"<dc:title[^>]*>(.*?)</dc:title>", text, re.S)
    return m.group(1).strip() if m else ""


def scan_epubs() -> list[dict]:
    rows = []
    for p in sorted(OUT_DIR.glob("*.epub")):
        title = epub_title(p)
        with zipfile.ZipFile(p) as z:
            names = z.namelist()
        rows.append({
            "file": p.name,
            "title": title,
            "mtime": datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).astimezone(),
            "size_mb": round(p.stat().st_size / 1048576, 2),
            "xhtml": sum(1 for n in names if n.lower().endswith((".xhtml", ".html", ".htm"))),
            "images": sum(1 for n in names if n.lower().endswith((".jpg", ".jpeg", ".png", ".webp", ".gif"))),
            "mode": "walkthrough" if "walkthrough" in p.name else ("tree" if "tree" in p.name else "other"),
        })
    return rows


def match(epubs: list[dict], books: list[dict]) -> dict[str, list[dict]]:
    by_title = {norm(b["title"]): b["book_id"] for b in books}
    out: dict[str, list[dict]] = {}
    for e in epubs:
        bid = MANUAL.get(e["title"])
        if not bid:
            key = norm(e["title"])
            bid = by_title.get(key)
            if not bid:
                cands = [k for k in by_title if key and (key in k or k in key)]
                if len(cands) == 1:
                    bid = by_title[cands[0]]
        e["book_id"] = bid
        if bid:
            out.setdefault(bid, []).append(e)
    return out


def md_table(header: list[str], rows: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |",
             "| " + " | ".join(":---" for _ in header) + " |"]
    lines += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true", help="force a fresh lint run")
    args = ap.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    results = load_lint(args.refresh)
    db = StoryGraphDB(DEFAULT_DB_PATH)
    meta = {b["book_id"]: b for b in db.list_books()}
    books = [{"book_id": k, "title": v["title"]} for k, v in meta.items()]
    epubs = scan_epubs()
    by_book = match(epubs, books)

    now = datetime.now().astimezone()
    head = subprocess.run(["git", "log", "-1", "--pretty=%h %ad %s", "--date=iso"],
                          cwd=REPO_ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace").stdout.strip()

    tiers: dict[int, list[dict]] = {0: [], 1: [], 2: []}
    for r in results:
        m = r["metrics"]
        book = meta[r["book_id"]]
        updated = datetime.fromisoformat(book["updated_at"].replace("Z", "+00:00")).astimezone()
        eps = by_book.get(r["book_id"], [])
        walk = [e for e in eps if e["mode"] == "walkthrough"]
        tiers[r["tier"]].append({
            "book_id": r["book_id"],
            "title": r["title"],
            "tier": r["tier"],
            "nodes": m["node_count"],
            "chars": m["total_chars"],
            "choice_edges": m["choice_edges"],
            "ends_good": m["good_or_true_end_count"],
            "cg_assets": m["cg_asset_count"],
            "inline_cg": m["inline_cg_count"],
            "scene_sep": m["scene_sep_count"],
            "l1": m["l1_heading_count"],
            "raw_pb": m["raw_untitled_pagebreaks"],
            "kinetic": m["is_kinetic"],
            "updated_at": updated.strftime("%Y-%m-%d %H:%M"),
            "errors": r["errors"],
            "epubs": [{"file": e["file"], "mode": e["mode"], "title": e["title"],
                       "mtime": e["mtime"].strftime("%Y-%m-%d %H:%M"),
                       "size_mb": e["size_mb"], "xhtml": e["xhtml"], "images": e["images"]} for e in eps],
            "has_walkthrough_epub": bool(walk),
            "walkthrough_stale": bool(walk) and max(e["mtime"] for e in walk) < updated,
        })

    total = len(results)
    t2 = sorted(tiers[2], key=lambda x: x["book_id"])
    t1 = sorted(tiers[1], key=lambda x: x["book_id"])
    t0 = sorted(tiers[0], key=lambda x: x["book_id"])

    md: list[str] = []
    md.append("# StoryGraph 分级汇总（Tier 0 / 1 / 2）")
    md.append("")
    md.append("- 生成时间：" + now.strftime("%Y-%m-%d %H:%M") + "（" + now.strftime("%Z") + "）")
    md.append("- 数据库：" + "data/story_graphs.sqlite"
              + "（%.1f MiB，最后写入 %s）" % (
                  DEFAULT_DB_PATH.stat().st_size / 1048576,
                  datetime.fromtimestamp(DEFAULT_DB_PATH.stat().st_mtime).strftime("%Y-%m-%d %H:%M")))
    md.append("- 判定工具：tools/lint_graph.py --all --json（契约见 docs/GRAPH_INPUT_CONTRACT.md）")
    md.append("- 产物目录：out/（%d 个 EPUB）" % len(epubs))
    md.append("- 代码版本：" + head)
    md.append("")

    md.append("## 1. 总览")
    md.append("")
    md.extend(md_table(
        ["Tier", "标签", "数量", "占比", "编译闸门"],
        [
            ["Tier 2", "Walkthrough-ready", len(t2), "%.0f%%" % (len(t2) / total * 100), "tree + walkthrough 均可"],
            ["Tier 1", "Linear / Tree-only", len(t1), "%.0f%%" % (len(t1) / total * 100), "仅 tree（walkthrough 需 --allow-incomplete）"],
            ["Tier 0", "Blocked", len(t0), "%.0f%%" % (len(t0) / total * 100), "全部拒绝"],
            ["合计", "—", total, "100%", "—"],
        ],
    ))
    md.append("")
    walk_n = sum(1 for t in t2 if t["has_walkthrough_epub"])
    md.append("- StoryGraphDB 收录 **%d** 部作品，其中 **%d 部已达 Tier 2**。" % (total, len(t2)))
    md.append("- Tier 2 里 **%d 部**已在 out/ 产出 walkthrough EPUB，**%d 部**尚未出书。"
              % (walk_n, len(t2) - walk_n))
    md.append("- out/ 另有 tree 版、早期单品版与测试 EPUB，不计入 Tier 2 产出。")
    md.append("")

    md.append("## 2. Tier 2 清单（%d 部 · Walkthrough-ready）" % len(t2))
    md.append("")
    rows = []
    for i, t in enumerate(t2, 1):
        ep = "、".join(e["file"] for e in t["epubs"] if e["mode"] == "walkthrough") or "**缺 EPUB**"
        if t["walkthrough_stale"]:
            ep += " ⚠️早于图更新"
        choice = "0（kinetic）" if t["kinetic"] else t["choice_edges"]
        rows.append([i, t["book_id"], t["title"], "{:,}".format(t["nodes"]), "{:,}".format(t["chars"]),
                     choice, t["ends_good"], t["cg_assets"], t["inline_cg"], t["scene_sep"], t["l1"], ep])
    md.extend(md_table(["#", "book_id", "标题", "节点", "字数", "选择边", "好/真结局",
                        "EventCG", "内嵌CG", "场景分隔", "L1", "walkthrough EPUB"], rows))
    md.append("")

    missing = [t for t in t2 if not t["has_walkthrough_epub"]]
    md.append("## 3. Tier 2 缺口：已达标但还没出 EPUB")
    md.append("")
    if missing:
        md.extend(md_table(
            ["book_id", "标题", "节点", "字数", "图最后更新", "说明"],
            [[t["book_id"], t["title"], "{:,}".format(t["nodes"]), "{:,}".format(t["chars"]), t["updated_at"],
              "6 维契约已通过，只差 graph_compile --mode walkthrough 出书"] for t in missing],
        ))
    else:
        md.append("无。")
    md.append("")

    stale = [t for t in t2 if t["walkthrough_stale"]]
    if stale:
        md.append("### 已出书但 EPUB 早于图更新（需重编译）")
        md.append("")
        for t in stale:
            newest = max(e["mtime"] for e in t["epubs"] if e["mode"] == "walkthrough")
            md.append("- " + t["book_id"] + " " + t["title"] + "：图 " + t["updated_at"] + " vs EPUB " + newest)
        md.append("")

    md.append("## 4. Tier 1 清单（%d 部 · 仅 tree 模式）" % len(t1))
    md.append("")
    md.append("图结构可读、能编成 tree 合订本，但缺全本要件。阻塞项分布（每部可命中多条）：")
    md.append("")
    blocker: dict[str, list[str]] = defaultdict(list)
    for t in t1 + t0:
        for e in t["errors"]:
            blocker[re.sub(r"\d+", "N", e)].append(t["book_id"])
    md.extend(md_table(["阻塞项", "命中作品数"],
                       [[k, len(v)] for k, v in sorted(blocker.items(), key=lambda kv: -len(kv[1]))]))
    md.append("")
    md.extend(md_table(
        ["book_id", "标题", "节点", "字数", "raw 分页残留", "选择边", "EventCG", "内嵌CG", "场景分隔", "L1"],
        [[t["book_id"], t["title"], "{:,}".format(t["nodes"]), "{:,}".format(t["chars"]), t["raw_pb"],
          t["choice_edges"], t["cg_assets"], t["inline_cg"], t["scene_sep"], t["l1"]] for t in t1],
    ))
    md.append("")

    md.append("## 5. Tier 0 清单（%d 部 · 禁止编译）" % len(t0))
    md.append("")
    if t0:
        md.extend(md_table(
            ["book_id", "标题", "节点", "字数", "raw 分页残留", "阻塞原因"],
            [[t["book_id"], t["title"], "{:,}".format(t["nodes"]), "{:,}".format(t["chars"]), t["raw_pb"],
              "；".join(t["errors"][:3])] for t in t0],
        ))
    else:
        md.append("无。")
    md.append("")

    md.append("## 6. 进度时间线（近 6 次提交）")
    md.append("")
    log = subprocess.run(["git", "log", "-6", "--pretty=%h|%ad|%s", "--date=format:%m-%d %H:%M"],
                         cwd=REPO_ROOT, capture_output=True, text=True,
                         encoding="utf-8", errors="replace").stdout.strip().splitlines()
    for line in log:
        h, d, s = line.split("|", 2)
        md.append("- " + h + "  " + d + "  " + s)
    md.append("")

    md.append("## 7. 下一步建议")
    md.append("")
    if missing:
        md.append("1. **先补产物**：%s 图已 Tier 2，只差 graph_compile --mode walkthrough 出 EPUB，成本最低。"
                  % "、".join(t["book_id"] for t in missing))
    raw_books = sum(1 for t in t1 if t["raw_pb"])
    md.append("2. **清 raw 分页残留**：%d 部 Tier 1 仍含未软化的硬分页；"
              "graph_compile._clean_node_raw_records 已有软化逻辑，可在图侧回填 pagebreak.chapter_title 后重跑 lint。" % raw_books)
    md.append("3. **Tier 1 主干**：%d 部普遍缺「选择边 / 结局标记 / 场景分隔 / 内嵌 CG」四件套，"
              "属旧格式导入图，需按作品逐部写 importer（近两次提交约 5-20 部/次）。" % (len(t1) + len(t0)))
    md.append("4. **Tier 0 排障**：%d 部卡在控制字符/编码层，先修文本再进统计。" % len(t0))
    md.append("")
    md.append("> 明细：out/tier_report.json（每部指标 + EPUB 对应关系）、out/tier_report.csv（一表一行）。")

    (OUT_DIR / "Tier分级汇总.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    payload = {
        "generated_at": now.isoformat(),
        "db": str(DEFAULT_DB_PATH),
        "head": head,
        "counts": {str(k): len(v) for k, v in tiers.items()},
        "books": sorted(t2 + t1 + t0, key=lambda x: x["book_id"]),
        "orphan_epubs": [e for e in epubs if not e["book_id"]],
    }
    (OUT_DIR / "tier_report.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1, default=str), encoding="utf-8")

    with (OUT_DIR / "tier_report.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["book_id", "title", "tier", "nodes", "chars", "choice_edges", "ends_good",
                    "cg_assets", "inline_cg", "scene_sep", "l1", "raw_pb", "is_kinetic",
                    "graph_updated_at", "walkthrough_epub", "epub_mtime", "epub_size_mb"])
        for t in sorted(t2 + t1 + t0, key=lambda x: x["book_id"]):
            walk = [e for e in t["epubs"] if e["mode"] == "walkthrough"]
            w.writerow([t["book_id"], t["title"], t["tier"], t["nodes"], t["chars"], t["choice_edges"],
                        t["ends_good"], t["cg_assets"], t["inline_cg"], t["scene_sep"], t["l1"], t["raw_pb"],
                        t["kinetic"], t["updated_at"],
                        walk[0]["file"] if walk else "", walk[0]["mtime"] if walk else "",
                        walk[0]["size_mb"] if walk else ""])

    print("tier counts: T2=%d T1=%d T0=%d" % (len(t2), len(t1), len(t0)))
    print("epubs=%d matched=%d orphan=%s" % (len(epubs), sum(len(v) for v in by_book.values()),
                                             [e["file"] for e in epubs if not e["book_id"]]))
    print("tier2 without walkthrough epub: %s" % [t["book_id"] for t in missing])
    print("tier2 stale epub: %s" % [t["book_id"] for t in stale])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
