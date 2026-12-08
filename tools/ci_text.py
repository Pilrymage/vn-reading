#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""CI gate for extracted text: encoding validity and language composition.

Catches the three failures seen in real books:

  mojibake      the source decoded with the wrong codec, producing replacement
                characters or a flood of half-width kana / Latin-1 debris
  mixed edition one book carrying several translations of the same scene
                (WEE shipped Japanese + English + Chinese side by side)
  raw script    a game with no translation, so the reader expected Chinese and
                got Japanese — reported, not failed, because it is legitimate

Exit code is non-zero only for a hard defect (mojibake / mixed edition), so this
can gate a build.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data" / "nitro_records"

REPLACEMENT = "\ufffd"
# Latin-1 mojibake shows up as characters from this set in long runs
MOJIBAKE_HINT = re.compile(r"[\u0080-\u00ff]{4,}")


def classify(text: str) -> str:
    kana = sum(1 for c in text if "\u3040" <= c <= "\u30ff")
    han = sum(1 for c in text if "\u4e00" <= c <= "\u9fff")
    latin = sum(1 for c in text if c.isascii() and c.isalpha())
    total = max(len(text), 1)
    if han and kana / han > 0.30:
        return "日"
    if han >= 3:
        return "中"
    if latin / total > 0.5:
        return "英"
    return "符号"


def check(path: Path) -> dict:
    d = json.loads(path.read_text(encoding="utf-8"))
    recs = [r for r in d.get("records", []) if r.get("text")]
    if not recs:
        return {"book": path.stem, "ok": False, "fatal": ["无正文"], "langs": {}}
    joined = "".join(r["text"] for r in recs)
    langs = Counter(classify(r["text"]) for r in recs)
    share = {k: round(v / len(recs), 3) for k, v in langs.items()}

    fatal: list[str] = []
    warn: list[str] = []

    bad = joined.count(REPLACEMENT)
    if bad:
        fatal.append(f"{bad} 个替换字符 U+FFFD（解码失败）")
    moj = len(MOJIBAKE_HINT.findall(joined))
    if moj > len(joined) * 0.02:
        fatal.append(f"疑似 Latin-1 乱码 {moj} 处")

    # a mixed edition shows the same scene in several scripts
    # Detect *interleaved* editions: three scripts alternate within a short
    # window, which is what "the same paragraph in three translations" looks
    # like. A book that is mostly one language with a translated appendix
    # must not be flagged.
    kinds = [classify(r["text"]) for r in recs]
    window = 12
    tri = sum(
        1
        for i in range(len(kinds) - window)
        if len({"中", "日", "英"} & set(kinds[i : i + window])) == 3
    )
    if tri > len(kinds) * 0.15:
        fatal.append(f"中日英在同一区段内交替出现 {tri} 处（多版本未去除）")
    real = [k for k in share if k in ("中", "日", "英")]
    if len(real) == 2 and min(share[k] for k in real) > 0.25:
        warn.append("双语混排")

    # Only Chinese counts as translated; English and Japanese are both raw.
    raw_share = share.get("日", 0) + share.get("英", 0)
    if raw_share > 0.05 and share.get("中", 0) < 0.60:
        warn.append(
            f"日英占比 {raw_share:.0%}（生肉，符合预期；仅中文视为熟肉）"
        )
    if d.get("tag") == "熟肉" and share.get("中", 0) < 0.60:
        warn.append("标记为熟肉但中文不足 60%（标签需修正）")

    # engine leftovers that should have been stripped
    leftover = sum(
        1
        for r in recs
        if r["text"].startswith(("@", "[", "*", ";")) and len(r["text"]) > 2
    )
    if leftover:
        warn.append(f"{leftover} 条引擎残留（@macro / [tag] 等）")

    return {
        "book": path.stem,
        "ok": not fatal,
        "fatal": fatal,
        "warn": warn,
        "langs": share,
        "records": len(recs),
        "chars": len(joined),
    }


def main() -> int:
    files = sorted(DATA.glob("*.json"))
    if len(sys.argv) > 1:
        want = set(sys.argv[1:])
        files = [f for f in files if any(w in f.stem for w in want)]
    bad = 0
    print(f"{'书':<44} {'段':>7} {'字':>9}  语言占比")
    print("-" * 92)
    for f in files:
        r = check(f)
        share = " ".join(f"{k}{v:.0%}" for k, v in sorted(r["langs"].items()))
        flag = "✗" if not r["ok"] else ("!" if r.get("warn") else "✓")
        print(f"{flag} {r['book'][:42]:<42} {r.get('records', 0):>7} {r.get('chars', 0):>9}  {share}")
        for msg in r["fatal"]:
            print(f"      ✗ {msg}")
        for msg in r.get("warn", []):
            print(f"      ! {msg}")
        if not r["ok"]:
            bad += 1
    print(f"\n{len(files) - bad}/{len(files)} 无硬错误")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
