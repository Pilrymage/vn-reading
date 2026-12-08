#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Map every sheet row to one of the seven Calibre library folders.

The sheet carries two classification columns:
    D  分类   剧情向 / 中二向 / 泪向 / 其他   (其他 is not split by fame)
    E  知名度 知名 / 小众

Seven folders result:
    剧情向-知名   剧情向-小众
    中二向-知名   中二向-小众
    泪向-知名     泪向-小众
    其他

`经典` marks titles already completed before this project started; they are
kept out of the download pipeline but still get a folder mapping so the
library stays consistent.
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"

GENRES = ("剧情向", "中二向", "泪向")
FAME = ("知名", "小众")
FOLDER_OTHER = "其他"
FOLDER_CLASSIC = "经典"


def folder_for(cat: str, fame: str) -> str:
    cat, fame = (cat or "").strip(), (fame or "").strip()
    if cat == FOLDER_CLASSIC:
        return FOLDER_CLASSIC
    if cat == FOLDER_OTHER or not cat:
        return FOLDER_OTHER
    if cat in GENRES:
        return f"{cat}-{fame}" if fame in FAME else f"{cat}-未分类"
    return FOLDER_OTHER


def load_rows() -> list[dict]:
    rows = json.loads((DATA / "sheet1_new.json").read_text(encoding="utf-8"))
    out = []
    for i, r in enumerate(rows[1:], start=2):
        def g(k: int) -> str:
            return str(r[k]).strip() if len(r) > k and r[k] is not None else ""

        en, ja, done, cat, fame = g(0), g(1), g(2), g(3), g(4)
        if not en and not ja:
            continue
        out.append(
            {
                "row": i,
                "en": en,
                "ja": ja,
                "done": done == "1",
                "cat": cat,
                "fame": fame,
                "folder": folder_for(cat, fame),
            }
        )
    return out


def main() -> int:
    rows = load_rows()
    todo = [r for r in rows if not r["done"]]
    print(f"总行 {len(rows)}  已读 {len(rows)-len(todo)}  未完成 {len(todo)}\n")

    buckets: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        buckets[r["folder"]].append(r)

    print("=== 七个分类文件夹 ===")
    for folder in sorted(buckets):
        items = buckets[folder]
        pend = sum(1 for x in items if not x["done"])
        print(f"  {folder:<12} 共{len(items):>3} 部   其中待处理 {pend:>3}")

    print("\n=== 未完成作品的分类 ===")
    c = Counter(r["folder"] for r in todo)
    for k, v in sorted(c.items(), key=lambda x: -x[1]):
        print(f"  {k:<12} {v:>3} 部")

    # keep the download plan in sync with the sheet
    plan_path = DATA / "download_plan.json"
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    by_row = {r["row"]: r for r in rows}
    extras = []
    for p in plan:
        meta = by_row.get(p["row"])
        if meta:
            p["folder"] = meta["folder"]
            p["cat"] = meta["cat"]
            p["fame"] = meta["fame"]
        else:
            # synthetic series volume: inherit the folder of its parent row
            parent = by_row.get(p["row"] % 1000)
            p["folder"] = parent["folder"] if parent else FOLDER_OTHER
            p["cat"] = parent["cat"] if parent else ""
            p["fame"] = parent["fame"] if parent else ""
            extras.append(p["row"])
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n已把分类写回 download_plan.json（{len(plan)} 条，其中系列补卷 {len(extras)} 条继承母行）")

    meta_out = DATA / "classification.json"
    meta_out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"分类明细 -> {meta_out.relative_to(DATA.parent)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
