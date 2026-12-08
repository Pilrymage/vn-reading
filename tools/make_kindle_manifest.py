#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Build the "push to Kindle" manifest: one best edition per 熟肉 title.

Same selection rule as `make_review_list.py` (structured edition beats flat,
per-route slices are not the title's full text), but resolved against the real
files on disk so a missing EPUB is reported instead of silently skipped.

Output: `data/kindle_manifest.json` + a printable table.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
LIBRARY = Path("F:/Galgame/Calibre")

# Variant suffixes that are slices of one title rather than the title itself.
SLICE = ("-al", "-le", "-ru", "-arcueid-true", "-akiha-true", "-ciel-true",
         "-hisui-true", "-kohaku-true")


def pick_edition(cands: list[Path], structured: bool) -> Path | None:
    if not cands:
        return None

    def rank(p: Path):
        stem = p.stem
        sliced = any(stem.endswith(s) for s in SLICE)
        tree = stem.endswith("-tree") or stem.endswith("-story")
        return (
            1 if sliced else 0,                      # never prefer a route slice
            0 if (structured and tree) else (1 if tree else 2),
            -p.stat().st_size,
        )

    return sorted(cands, key=rank)[0]


def sha256(p: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for block in iter(lambda: fh.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def main() -> int:
    audit = json.loads((DATA / "中文审计.json").read_text(encoding="utf-8"))
    table = json.loads((DATA / "进度总表.json").read_text(encoding="utf-8"))
    by_row = {r["row"]: r for r in table}

    # row -> best audit record
    best: dict[int, dict] = {}
    for a in audit:
        if a["tag"] != "熟肉":
            continue
        head = a["file"].split("-", 1)[0]
        row = int(head) if head.isdigit() else -1
        if row < 0:
            continue
        rank = (0 if a.get("structure") not in (None, "", "平铺") else 1, -a["chars"])
        cur = best.get(row)
        if cur is None or rank < cur["_rank"]:
            best[row] = {**a, "_rank": rank, "row": row}

    entries, missing = [], []
    for row, a in sorted(best.items()):
        meta = by_row.get(row, {})
        folder = meta.get("folder") or ""
        prefix = f"{row:03d}-" if row < 1000 else f"{row}-"
        cands = [p for p in LIBRARY.rglob("*.epub")
                 if p.parent.name.startswith(prefix)]
        structured = a.get("structure") not in (None, "", "平铺")
        pick = pick_edition(cands, structured)
        if pick is None:
            missing.append((row, meta.get("title_en") or a["root"], folder))
            continue
        entries.append({
            "row": row,
            "title": meta.get("title_en") or a["root"],
            "category": folder or "未分类",
            "dialogue_chars": a["chars"],
            "structure": a.get("structure") or "平铺",
            "path": str(pick),
            "name": pick.name,
            "bytes": pick.stat().st_size,
            "sha256": sha256(pick),
        })

    out = DATA / "kindle_manifest.json"
    out.write_text(json.dumps(entries, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"{'行':>6} {'分类':<10} {'字数':>10}  书名 / 文件")
    for e in entries:
        print(f"{e['row']:>6} {e['category']:<10} {e['dialogue_chars']:>10,}  "
              f"{e['title']}  ->  {e['name']}")
    total = sum(e["bytes"] for e in entries)
    print(f"\n共 {len(entries)} 本，{total/1048576:.1f} MiB")
    if missing:
        print(f"\n缺书 {len(missing)}：")
        for row, title, folder in missing:
            print(f"  {row}  {title}  ({folder})")
    by_cat: dict[str, list] = {}
    for e in entries:
        by_cat.setdefault(e["category"], []).append(e)
    print("\n按目录：")
    for cat, items in sorted(by_cat.items()):
        print(f"  {cat}: {len(items)} 本, {sum(i['bytes'] for i in items)/1048576:.1f} MiB")
    print(f"\n-> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
