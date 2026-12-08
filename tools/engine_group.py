#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Guess the engine of every planned game from its archive file name and size.

The archive name carries the publisher tag (`[050930][Nitro+]`), which is the
single most informative signal available before downloading. A publisher maps
to an engine far more reliably than a game title does, and the pairing below is
grounded in the two engines already implemented plus the ones still missing.
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"

# publisher (as it appears in `[<date>][<publisher>]`) -> engine
PUBLISHER_ENGINE = {
    # Nitro+ family: script.pak / SCRIPT.PK2, already implemented
    "nitro+": "nitroplus",
    "nitroplus": "nitroplus",
    "ニトロプラス": "nitroplus",
    "5pb.": "nitroplus",
    "5pb": "nitroplus",
    "mages.": "nitroplus",
    "mages. game": "nitroplus",
    "light": "nitroplus",
    "liar-soft": "nitroplus",
    "propeller": "nitroplus",
    "regista": "nitroplus",
    "07th expansion": "nitroplus-nss",
    # NScripter family: nscript.dat, implemented
    "type-moon": "nscripter",
    "key": "nscripter",
    "tactics": "nscripter",
    "d.o.": "nscripter",
    "circus": "nscripter",
    "august": "nscripter",
    # KiriKiri: .xp3 archives, not implemented yet
    "pulltop": "kirikiri",
    "frontwing": "kirikiri",
    "makura": "kirikiri",
    "overdrive": "kirikiri",
    "innocent grey": "kirikiri",
    "akabeesoft2": "kirikiri",
    "akabeisoft2": "kirikiri",
    "palette": "kirikiri",
    "yuzusoft": "kirikiri",
    "saga planets": "kirikiri",
    "cuffs": "kirikiri",
    "cube": "kirikiri",
    "whirlpool": "kirikiri",
    "hoo": "kirikiri",
    "waffle": "kirikiri",
    "clockup": "kirikiri",
    "black cyc": "kirikiri",
    "minori": "kirikiri",
    "mangagamer": "kirikiri",
    "nekoNyan".lower(): "kirikiri",
    "shiravune": "kirikiri",
    "sekaiproject".lower(): "kirikiri",
    "sekai project": "kirikiri",
    "frontwing usa": "kirikiri",
    "aquaplus": "kirikiri",
    "leaf": "kirikiri",
    # additional studios whose engine is documented in the community
    "kid": "kirikiri",          # Ever17 / Remember11 use KID's own engine
    "elf": "kirikiri",          # YU-NO (1996) is elf's own
    "パープルソフトウェア": "kirikiri",
    "moonstone": "kirikiri",
    "kemco": "kirikiri",
    "ユニゾンシフト：ブロッサム": "kirikiri",
    "heliodor": "kirikiri",
    "circletempo": "kirikiri",
    "暁works": "kirikiri",
    "tail wind": "kirikiri",
    "lass": "kirikiri",
    "3rdeye": "kirikiri",
    "黒彩黄泉路": "kirikiri",
    "lycoris": "kirikiri",
    "success corp.": "kirikiri",
    "シルキーズプラス wasabi": "kirikiri",
    "flyingshine": "kirikiri",
    "工画堂スタジオ": "kirikiri",
    "life0": "kirikiri",
    "stage": "kirikiri",
    "qoobrand": "kirikiri",
    "laplacian": "kirikiri",
    "ruf": "kirikiri",
    "スペルメーション": "kirikiri",
    "spicy tails": "kirikiri",
}

# evidence in the file name that overrides the publisher guess
NAME_HINTS = [
    (re.compile(r"\.xp3|xp3", re.I), "kirikiri"),
    (re.compile(r"nscript", re.I), "nscripter"),
    (re.compile(r"script\.pak|\.pk2", re.I), "nitroplus"),
]


def publisher_of(filename: str) -> str:
    m = re.search(r"\[[^\]]*\]\s*\[([^\]]+)\]", filename)
    if m:
        return m.group(1).strip()
    m = re.search(r"\[([^\]]+)\]", filename)
    return m.group(1).strip() if m else ""


def engine_of(item: dict, devs: list[str]) -> tuple[str, str]:
    """Return (engine, evidence), preferring filename hints over developer data."""
    name = item.get("file") or ""
    for pat, eng in NAME_HINTS:
        if pat.search(name):
            return eng, f"filename pattern {pat.pattern}"
    pub = publisher_of(name)
    key = pub.lower()
    if key in PUBLISHER_ENGINE:
        return PUBLISHER_ENGINE[key], f"publisher [{pub}]"
    # VNDB developer names are cleaner than archive-name tags
    for d in devs:
        k = d.strip().lower()
        if k in PUBLISHER_ENGINE:
            return PUBLISHER_ENGINE[k], f"VNDB developer {d!r}"
    low = name.lower()
    for k, eng in PUBLISHER_ENGINE.items():
        if k and k in low:
            return eng, f"keyword {k!r} in name"
    for d in devs:
        low_dev = d.strip().lower()
        for k, eng in PUBLISHER_ENGINE.items():
            if k and k in low_dev:
                return eng, f"VNDB developer keyword {d!r}"
    return "unknown", "no signal"


def main() -> int:
    plan = json.loads((DATA / "download_plan.json").read_text(encoding="utf-8"))
    details = json.loads((DATA / "vndb_details.json").read_text(encoding="utf-8"))
    rows = []
    for p in plan:
        devs = [d["name"] for d in (details.get(p.get("vndb") or "", {}).get("developers") or [])]
        eng, why = engine_of(p, devs)
        rows.append(
            {
                "row": p["row"],
                "title": p["title_en"],
                "tag": p.get("tag"),
                "gib": round((p.get("bytes") or 0) / 1024**3, 2),
                "folder": p.get("folder"),
                "publisher": publisher_of(p.get("file") or "") or (devs[0] if devs else ""),
                "engine": eng,
                "evidence": why,
                "file": p.get("file"),
            }
        )

    print("=== 按引擎分组（全 88 条） ===")
    by_eng: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_eng[r["engine"]].append(r)
    for eng, items in sorted(by_eng.items(), key=lambda kv: -len(kv[1])):
        gib = sum(i["gib"] for i in items)
        print(f"  {eng:<16} {len(items):>3} 部  {gib:>7.1f} GiB")

    print("\n=== 熟肉子集（本次下载范围） ===")
    cooked = [r for r in rows if r["tag"] == "熟肉"]
    by_eng2: dict[str, list[dict]] = defaultdict(list)
    for r in cooked:
        by_eng2[r["engine"]].append(r)
    for eng, items in sorted(by_eng2.items(), key=lambda kv: -len(kv[1])):
        gib = sum(i["gib"] for i in items)
        print(f"  {eng:<16} {len(items):>3} 部  {gib:>7.1f} GiB")

    print("\n=== 分公司 Top 12 ===")
    for pub, n in Counter(r["publisher"] for r in rows if r["publisher"]).most_common(12):
        engs = Counter(r["engine"] for r in rows if r["publisher"] == pub)
        print(f"  {pub:<22} {n:>2} 部  -> {dict(engs)}")

    print("\n=== 引擎未知的条目 ===")
    for r in rows:
        if r["engine"] == "unknown":
            print(f'  row{r["row"]:>6} {r["title"][:26]:<26} {r["file"][:56]}')

    (DATA / "engine_groups.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n-> data/engine_groups.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
