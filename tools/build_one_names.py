#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""ONE：按场景统计人物名 / 关键概念出现次数（只读，用于判路线归属）。

数据来自现成的平铺记录（`section` 标签 = 场景号），不重新解包。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
DATA = Path(__file__).resolve().parent.parent / "data"
ROOT = "096-One To the Radiant Season"

NAMES = ["長森", "七瀬", "みさき", "茜", "詩子", "椎名", "深山", "氷上",
         "澪", "繭", "瑞佳", "里村", "住井", "南", "広瀬"]
CONCEPTS = ["永遠の世界", "現実", "永遠", "約束", "海"]


def main() -> int:
    d = json.loads((DATA / "nitro_records" / f"{ROOT}.json").read_text(encoding="utf-8"))
    scenes: list[dict] = []
    cur = None
    for r in d["records"]:
        if r["kind"] == "part":
            continue
        if r["kind"] == "section":
            m = re.search(r"SEEN(\d{4})", r["text"])
            cur = {"num": int(m.group(1)) if m else -1, "label": r["text"],
                   "text": [], "date": r["text"].split(" · ")[-1] if " · " in r["text"] else ""}
            scenes.append(cur)
            continue
        if cur is not None:
            cur["text"].append(r["text"])
    for s in scenes:
        blob = "".join(s["text"])
        row = {n: blob.count(n) for n in NAMES if blob.count(n)}
        con = {c: blob.count(c) for c in CONCEPTS if blob.count(c)}
        s["names"] = row
        s["concepts"] = con
        s["chars"] = len(blob)
    print(f"{'场景':>6} {'字':>6}  人物 / 概念")
    for s in scenes:
        nm = " ".join(f"{k}{v}" for k, v in sorted(s["names"].items(), key=lambda x: -x[1]))
        cc = " ".join(f"{k}{v}" for k, v in s["concepts"].items())
        print(f"{s['num']:>6} {s['chars']:>6}  {nm}  |  {cc}")
    # 全库计数
    allblob = "".join("".join(s["text"]) for s in scenes)
    print("\n全库：", {n: allblob.count(n) for n in NAMES if allblob.count(n)})
    print("概念：", {c: allblob.count(c) for c in CONCEPTS if allblob.count(c)})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
