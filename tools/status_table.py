#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Build the hand-off status table: one row per planned title.

Every column is derived from data already on disk, never from memory:

    plan          data/download_plan.json      what we intended to download
    report        data/download_report.json    what actually arrived
    engine        data/engine_report.json      engine, by file signature
    trials        data/engine_trials/*.json    what a delegated agent found
    records       data/nitro_records/*.json    the text we actually extracted
    library       F:/Galgame/Calibre           the EPUBs we published

Output: data/进度总表.json plus a printable table, so the next agent can start
from facts instead of re-deriving them.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
LIBRARY = Path("F:/Galgame/Calibre")
RECORDS = DATA / "nitro_records"

TEXT_KINDS = {"speech", "narration", "choice", "text"}

# Titles whose story structure has been reconstructed into a tree or route set,
# with the builder that does it. Everything else is a flat linear dump.
STRUCTURED = {
    59: ("树状 + 五线", "build_tree.py / build_routes.py"),
    58: ("树状 5 部 79 节", "build_demonbane_tree.py"),
    35: ("树状 6 部", "build_meteor.py"),
    33: ("章形 30 部", "build_ciconia.py"),
    50: ("五主角 × 章节", "build_428_story.py"),
    51: ("四季 × 篇章", "build_rgd_story.py"),
    19: ("视角 × 路线 6 部 365 节", "build_ever17_tree.py"),
    21: ("10 章 + 支线 18 部 318 节", "build_chaoshead_tree.py"),
    30: ("8 輪廻 × 51 日 264 场景", "build_raging_story.py"),
    42: ("7 部（.gsc 序号族）", "build_cannonball_tree.py"),
    48: ("中文单版本 5 部 145 节", "build_myth_tree.py"),
    54: ("6 编 20 日目", "build_killerqueen_tree.py"),
    77: ("11 部 120 分歧点", "build_aoishiro_tree.py"),
    92: ("8 幕 51 场 150 脚本", "build_swan_story.py"),
    99: ("11 部 14 节", "build_majokoi_tree.py"),
    31: ("5 話 + 末段", "build_leyline_tree.py"),
    43: ("23 部（8 話+副章節）", "build_forest_tree.py"),
    60: ("12 部 305 幕", "build_kagetsu_tree.py"),
    98: ("8 部 82 幕", "build_narcissu.py"),
    45001: ("三幕 → 8 章 80 場", "build_wee.py"),
    45002: ("三幕 → 11 章 50 場", "build_wee.py"),
    45003: ("三幕 → 11 章 65 場", "build_wee.py"),
    78: ("12 部 127 幕（6+3 线）", "build_lb_tree.py"),
    57: ("8 部 35 块 443 幕", "build_dies_tree.py"),
    95: ("9 路线 72 章", "build_sevendays_tree.py"),
    101: ("9 章 178 节", "build_maggot_tree.py"),
    40: ("15 部 137 幕", "build_gahkthun_tree.py"),
    68: ("27 部 410 幕", "build_11eyes_tree.py"),
    14: ("7 部 236 节 885 幕", "build_yuno_tree.py"),
    36: ("16 部 299 节", "build_rn_tree.py"),
    44: ("12 部 251 节", "build_io_tree.py"),
    24: ("7 部（攻略序）", "build_himawari_tree.py"),
    25: ("8 部 + 附录", "build_island_tree.py"),
    80: ("5 部（3 线 + 结局）", "build_kirakira_tree.py"),
    26: ("7 部 + 幕間", "build_hapymaher_tree.py"),
    88: ("4 部（共通+三线）", "build_trinoline_tree.py"),
    75: ("12 章", "build_fatal_tree.py"),
    87: ("17 部 139 节", "build_ab_tree.py"),
    37: ("15 章 51 話", "build_iwaihime_tree.py"),
    39: ("13 部 421 节", "build_inganock.py"),
    47: ("28 部 175 节", "build_moon_struct.py"),
    90: ("6 部", "build_nanairo_tree.py"),
    93: ("6 部 180 幕", "build_symphonic_tree.py"),
    96: ("9 部 113 节", "build_one_tree.py"),
    76: ("6 部 102 节", "build_pygmalion_tree.py"),
    83: ("9 部", "extract_kanon.py"),
    91: ("8 部 + 4 附录", "build_sp_tree.py"),
    103: ("7 段 74 幕", "build_newton_tree.py"),
    106: ("4 部 62 节点", "build_yumemiru_tree.py"),
    34: ("8 部 70 场", "build_flowers_tree.py"),
    29: ("6 部 34 节（多周目）", "build_totono.py"),
    52: ("第一夜 7 話", "build_higanbana.py"),
    52001: ("第二夜 7 話", "build_higanbana.py"),
    22: ("序章+11 章+支线", "build_chaoschild_tree.py"),
    38: ("39 幕（StringMap 序）", "build_adabana_tree.py"),
    63: ("2 部 5 节（9 块）", "build_kikokugai_tree.py"),
    64: ("5 部 25 节", "build_hanachirasu.py"),
    66: ("3 章 51 场", "build_ikabey_tree.py"),
    69: ("15 章 46 场景", "build_9nine_tree.py"),
    71: ("4 部 46 节", "build_drakoi.py"),
    73: ("5 章", "build_nenokami_tree.py"),
    86: ("4 部 21 幕", "build_eden.py"),
    94: ("序章+4 章+结末+终章", "build_atri_tree.py"),
    105: ("6 部 51 节", "build_kana_tree.py"),
    98001: ("4 部 34 节", "build_narcissu1.py"),

}


def load() -> tuple[list[dict], dict, dict, dict]:
    plan = json.loads((DATA / "download_plan.json").read_text(encoding="utf-8"))
    report = {r["row"]: r for r in json.loads((DATA / "download_report.json").read_text(encoding="utf-8"))}
    engine = {r["row"]: r for r in json.loads((DATA / "engine_report.json").read_text(encoding="utf-8"))}
    trials: dict[int, dict] = {}
    for p in (DATA / "engine_trials").glob("*.json"):
        t = json.loads(p.read_text(encoding="utf-8"))
        # Trial reports are written by delegated agents, so the top level may be
        # a list of entries instead of one report object; skip rather than crash.
        if not isinstance(t, dict):
            continue
        # A trial report is written by a delegated agent, so its shape varies:
        # `titles` may be a list, a dict keyed by game root, or absent. Accepting
        # all three keeps one sloppy report from breaking the whole hand-off table.
        raw = t.get("titles")
        items = raw.values() if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
        for item in items:
            if not isinstance(item, dict):
                continue
            root = item.get("root", "")
            m = re.match(r"(\d+)", str(root))
            if m:
                trials[int(m.group(1))] = {"slug": t.get("slug", p.stem), **item}
    return plan, report, engine, trials


def record_index() -> dict[int, list[dict]]:
    """row -> list of record summaries (a row can have a tree and 5 routes)."""
    out: dict[int, list[dict]] = {}
    for p in RECORDS.glob("*.json"):
        d = json.loads(p.read_text(encoding="utf-8"))
        m = re.match(r"(\d+)", d.get("root") or p.stem)
        if not m:
            continue
        row = int(m.group(1))
        recs = [r for r in d.get("records", []) if r.get("kind") in TEXT_KINDS and r.get("text")]
        if not recs:
            # A record file that carries only a failure report (evidence in
            # `status`/`note`) must not make the title look extracted: that would
            # inflate the headline count with books nobody can read.
            continue
        joined = "".join(r["text"] for r in recs)
        kana = sum(1 for c in joined if "\u3040" <= c <= "\u30ff")
        han = sum(1 for c in joined if "\u4e00" <= c <= "\u9fff")
        zh = han and kana / max(han, 1) <= 0.30
        out.setdefault(row, []).append(
            {
                "file": p.name,
                "root": d.get("root") or p.stem,
                "engine": d.get("engine", ""),
                "source": d.get("file", ""),
                "tag": d.get("tag", "?"),
                "records": len(recs),
                "chars": len(joined),
                "chinese": bool(zh),
                "route": d.get("route", ""),
                "bad": joined.count("\ufffd"),
            }
        )
    for row in out:
        out[row].sort(key=lambda r: -r["chars"])
    return out


def library_index() -> dict[int, list[dict]]:
    out: dict[int, list[dict]] = {}
    if not LIBRARY.exists():
        return out
    for epub in LIBRARY.rglob("*.epub"):
        m = re.match(r"(\d+)", epub.parent.name)
        if not m:
            continue
        out.setdefault(int(m.group(1)), []).append(
            {
                "epub": epub.name,
                "folder": epub.parent.parent.name,
                "book_dir": epub.parent.name,
                "kib": epub.stat().st_size // 1024,
            }
        )
    return out


def main() -> int:
    plan, report, engine, trials = load()
    recs = record_index()
    lib = library_index()

    rows = []
    for item in plan:
        row = item["row"]
        e = engine.get(row, {})
        t = trials.get(row, {})
        has = recs.get(row, [])
        books = lib.get(row, [])
        best = has[0] if has else None
        structured = STRUCTURED.get(row)
        rows.append(
            {
                "row": row,
                "title_en": item.get("title_en") or "",
                "title_ja": item.get("title_ja") or "",
                "vndb": item.get("vndb") or "",
                "folder": item.get("folder") or "",
                "planned_tag": item.get("tag") or "",
                "downloaded": row in report,
                "download_state": report.get(row, {}).get("state", ""),
                "size_gib": item.get("size"),
                "engine": e.get("engine") or "",
                "engine_evidence": e.get("evidence") or "",
                "trial_slug": t.get("slug", ""),
                "trial_status": t.get("status", ""),
                "trial_obstacle": (t.get("obstacle") or "")[:400],
                "extracted": bool(has),
                "record_files": [r["file"] for r in has],
                "records": best["records"] if best else 0,
                "chars": best["chars"] if best else 0,
                "chinese": any(r["chinese"] for r in has),
                "record_engine": best["engine"] if best else "",
                "record_source": best["source"] if best else "",
                "structure": structured[0] if structured else ("平铺" if has else ""),
                "structure_builder": structured[1] if structured else "",
                "epub_count": len(books),
                "epubs": [b["epub"] for b in books],
                "proofread": "未校对",
            }
        )

    (DATA / "进度总表.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

    dl = [r for r in rows if r["downloaded"]]
    got = [r for r in rows if r["extracted"]]
    zh = [r for r in got if r["chinese"]]
    pub = [r for r in rows if r["epub_count"]]
    print(f"计划 {len(rows)} 部 / 已下载 {len(dl)} 部 / 抽到文本 {len(got)} 部 / 中文 {len(zh)} 部 / 已出书 {len(pub)} 部")
    print()
    print(f"{'行':>5} {'标题':<30} {'下载':<4} {'引擎':<18} {'段':>7} {'字':>9} {'中':<2} {'书':>2} {'结构'}")
    print("-" * 108)
    for r in rows:
        if not r["downloaded"]:
            continue
        print(
            f"{r['row']:>5} {r['title_en'][:29]:<30} {'✓' if r['downloaded'] else '':<4} "
            f"{(r['record_engine'] or r['engine'])[:17]:<18} {r['records']:>7} {r['chars']:>9} "
            f"{'中' if r['chinese'] else '  '} {r['epub_count']:>2} {r['structure']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())



