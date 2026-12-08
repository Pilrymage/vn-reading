#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Aggregate every engine trial into one status table.

Reads `data/engine_trials/*.json` (written by the per-engine agents) plus the
record files actually produced, and cross-checks the two: an agent that claims
`ok` but left no record file, or whose record file fails the text CI, is
downgraded. That cross-check is the whole point — a self-reported success list
is worth nothing on its own.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
TRIALS = DATA / "engine_trials"
RECORDS = DATA / "nitro_records"

sys.path.insert(0, str(Path(__file__).resolve().parent))


def record_stats(root: str) -> dict | None:
    p = RECORDS / f"{root}.json"
    if not p.exists():
        return None
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    recs = [r for r in d.get("records", []) if r.get("text")]
    joined = "".join(r["text"] for r in recs)
    kana = sum(1 for c in joined if "\u3040" <= c <= "\u30ff")
    han = sum(1 for c in joined if "\u4e00" <= c <= "\u9fff")
    bad = joined.count("\ufffd")
    return {
        "records": len(recs),
        "chars": len(joined),
        "han": han,
        "kana": kana,
        "bad": bad,
        "tag": d.get("tag", "?"),
        "engine": d.get("engine", ""),
        "file": d.get("file", ""),
    }


def load_trials() -> list[dict]:
    out = []
    if not TRIALS.exists():
        return out
    for p in sorted(TRIALS.glob("*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            print(f"! {p.name}: 非法 JSON ({exc})")
            continue
        d.setdefault("slug", p.stem)
        out.append(d)
    return out


def main() -> int:
    trials = load_trials()
    if not trials:
        print("还没有 data/engine_trials/*.json")
        return 1

    rows = []
    for t in trials:
        for item in t.get("titles", []):
            root = item.get("root", "")
            real = record_stats(root)
            claimed = item.get("status", "?")
            verdict = claimed
            note = item.get("notes", "")
            if claimed == "ok":
                if not real:
                    verdict = "虚报"
                    note = "声称 ok 但没有记录文件"
                elif real["records"] < 200 or real["chars"] < 20000:
                    verdict = "偏薄"
                    note = f'实际仅 {real["records"]} 段 / {real["chars"]} 字'
                elif real["bad"]:
                    verdict = "有乱码"
                    note = f'U+FFFD x{real["bad"]}'
            rec = real or {}
            rows.append(
                {
                    "slug": t["slug"],
                    "engine": t.get("engine", ""),
                    "root": root,
                    "claimed": claimed,
                    "verdict": verdict,
                    "records": rec.get("records", item.get("records", 0)),
                    "chars": rec.get("chars", item.get("chars", 0)),
                    "tag": rec.get("tag", "?"),
                    "source": item.get("source", ""),
                    "obstacle": item.get("obstacle", ""),
                    "note": note,
                }
            )

    rows.sort(key=lambda r: (r["slug"], r["root"]))
    print(f"{'包':<12} {'游戏':<34} {'判定':<7} {'段':>7} {'字':>9} {'标签':<5} 来源")
    print("-" * 118)
    for r in rows:
        print(
            f"{r['slug'][:11]:<12} {r['root'][:33]:<34} {r['verdict']:<7} "
            f"{r['records']:>7} {r['chars']:>9} {r['tag']:<5} {r['source'][:34]}"
        )
        if r["obstacle"]:
            print(f"{'':<12} 卡点: {r['obstacle'][:96]}")
        elif r["note"]:
            print(f"{'':<12} 备注: {r['note'][:96]}")

    ok = [r for r in rows if r["verdict"] in ("ok", "partial", "偏薄")]
    print()
    print(f"共 {len(rows)} 部，可用 {len(ok)} 部")
    total_chars = sum(r["chars"] for r in ok)
    print(f"可用正文合计 {total_chars:,} 字")
    zh = [r for r in ok if r["tag"] == "熟肉"]
    print(f"其中中文熟肉 {len(zh)} 部 / {sum(r['chars'] for r in zh):,} 字")

    (DATA / "engine_matrix.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
