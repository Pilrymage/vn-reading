#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Audit every record for real Chinese, not just "decodes without error".

The text CI (`ci_text.py`) already fails hard on U+FFFD and on three languages
alternating inside one paragraph. It does not answer the questions that matter
for a reader, which this tool does per book and per chapter:

* is the book that claims 熟肉 actually Chinese, chapter by chapter, or is the
  Chinese confined to an early patch block?
* is it mojibake that happens to look like CJK? Half-width katakana and rare
  CJK-extension characters are the fingerprint of CP932 read as GBK (`栚偑`),
  and no ratio of "han characters" catches that.
* does the same dialogue repeat (a duplicated block from overlapping scenes)?
* is speaker attribution usable, and are the names plausible (not `角色001`)?

Output: `data/中文审计.json` plus a table. Exit status is 1 when a book tagged
熟肉 fails the Chinese floor, so it can gate publishing.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
RECORDS = DATA / "nitro_records"

TEXT_KINDS = {"speech", "narration", "choice", "text"}
SLOT_NAME = re.compile(r"^(角色|キャラ|char|Chara|speaker)?\d{2,4}$", re.I)

# A minimal simplified/traditional probe. The pairs are ones that never appear
# in the other script, so counting them needs no dictionary — enough to tell a
# reader which edition they are opening.
SIMPLIFIED_ONLY = set("这个们说时会为后发学实国对开关门问题点长东车马鸟风飞书画听写买卖读语汉难样么几从众仅价众优会")
TRADITIONAL_ONLY = set("這個們說時會為後發學實國對開關門問題點長東車馬鳥風飛書畫聽寫買賣讀語漢難樣麼幾從眾僅價優")


def script_style(text: str) -> str:
    simp = sum(1 for c in text if c in SIMPLIFIED_ONLY)
    trad = sum(1 for c in text if c in TRADITIONAL_ONLY)
    if simp + trad < 50:
        return "?"
    ratio = trad / (simp + trad)
    if ratio > 0.8:
        return "繁"
    if ratio < 0.2:
        return "简"
    return "混"


def ratios(text: str) -> dict:
    n = max(len(text), 1)
    han = sum(1 for c in text if "\u4e00" <= c <= "\u9fff")
    kana = sum(1 for c in text if "\u3040" <= c <= "\u30ff")
    half = sum(1 for c in text if "\uff61" <= c <= "\uff9f")
    latin = sum(1 for c in text if c.isascii() and c.isalpha())
    # Characters outside the common BMP blocks: mojibake and rare CJK land here.
    odd = sum(1 for c in text if "\U00020000" <= c <= "\U0003ffff" or "\ue000" <= c <= "\uf8ff")
    return {
        "chars": len(text),
        "han": round(han / n, 3),
        "kana": round(kana / n, 3),
        "half_kana": half,
        "latin": round(latin / n, 3),
        "odd": odd,
        "bad": text.count("\ufffd"),
    }


def chapters(records: list[dict]) -> list[list[dict]]:
    out, cur = [], []
    for r in records:
        if r.get("kind") in ("part", "pagebreak"):
            if cur:
                out.append(cur)
            cur = []
        if r.get("kind") in TEXT_KINDS:
            cur.append(r)
    if cur:
        out.append(cur)
    return out


def audit_one(path: Path) -> dict:
    d = json.loads(path.read_text(encoding="utf-8"))
    recs = [r for r in d.get("records", []) if r.get("kind") in TEXT_KINDS and r.get("text")]
    joined = "".join(r["text"] for r in recs)
    base = ratios(joined)

    speech = [r for r in recs if r["kind"] == "speech"]
    named = [r for r in speech if (r.get("speaker") or "").strip()]
    slot = [r for r in named if SLOT_NAME.match(r["speaker"].strip())]

    chs = chapters(d.get("records", []))
    per_ch, leaks = [], 0
    for ch in chs:
        t = "".join(r["text"] for r in ch)
        if len(t) < 200:
            continue
        rr = ratios(t)
        per_ch.append(rr["han"])
        # A patch that only half-arrived leaves whole chapters in Japanese or
        # English; a book-level average hides that, a chapter count does not.
        if rr["kana"] > 0.15 or rr["latin"] > 0.25:
            leaks += 1
    zh_chapters = [x for x in per_ch if x >= 0.5]

    # Repeated sentences: a duplicated block is invisible to a total-char count.
    keys = Counter(r["text"].strip() for r in recs if len(r["text"].strip()) >= 12)
    dup = sum(c - 1 for c in keys.values() if c > 1)

    # Lines still in Japanese/English inside a Chinese book: a patch that only
    # covered part of the script leaves whole lines behind, and a per-chapter
    # ratio hides it because each line is short.
    jp_lines = en_lines = 0
    for r in recs:
        t = r["text"]
        n = max(len(t), 1)
        kana = sum(1 for c in t if "\u3040" <= c <= "\u30ff")
        latin = sum(1 for c in t if c.isascii() and c.isalpha())
        if kana / n > 0.30:
            jp_lines += 1
        elif latin / n > 0.5:
            en_lines += 1

    tag = d.get("tag", "")
    verdict = "ok"
    if tag == "熟肉":
        if base["han"] < 0.6:
            verdict = "not-chinese"
        elif base["half_kana"] > len(joined) * 0.01:
            verdict = "mojibake?"
        elif leaks > max(1, len(per_ch) // 10):
            verdict = "language-leak"
        elif per_ch and len(zh_chapters) / len(per_ch) < 0.6:
            verdict = "partial-chinese"
    if tag == "熟肉" and jp_lines > max(20, len(recs) // 20):
        verdict = "jp-residue"
    if base["odd"] > len(joined) * 0.01:
        verdict = "odd-chars"

    return {
        "root": d.get("root") or path.stem,
        "file": path.name,
        "tag": tag,
        "engine": d.get("engine", ""),
        "records": len(recs),
        "chars": base["chars"],
        "han": base["han"],
        "kana": base["kana"],
        "half_kana": base["half_kana"],
        "latin": base["latin"],
        "bad": base["bad"],
        "chapters": len(per_ch),
        "leak_chapters": leaks,
        "zh_chapters": len(zh_chapters),
        "speech": len(speech),
        "named_ratio": round(len(named) / max(len(speech), 1), 3),
        "slot_names": len(slot),
        "script": script_style(joined),
        "jp_lines": jp_lines,
        "en_lines": en_lines,
        "dup_sentences": dup,
        "verdict": verdict,
    }


def main() -> int:
    files = sorted(RECORDS.glob("*.json"))
    rows = [audit_one(p) for p in files]

    # Second pass: a common-character whitelist built from the corpus itself.
    #
    # This is the only automatic check that catches text which is made of *valid
    # Chinese characters but the wrong ones*. Chaos;Child's glyph-table OCR
    # produced `跫` for `这` and `圯` for `在`; every ratio in the first pass looks
    # healthy because those are legitimate hanzi. Real prose lives inside the few
    # thousand most frequent characters, OCR confusion does not.
    freq = Counter()
    for p in files:
        d = json.loads(p.read_text(encoding="utf-8"))
        if d.get("tag") != "熟肉":
            continue
        for r in d.get("records", []):
            if r.get("kind") in TEXT_KINDS:
                freq.update(r.get("text") or "")
    whitelist = {c for c, _ in freq.most_common(3000)}

    for r, p in zip(rows, files):
        d = json.loads(p.read_text(encoding="utf-8"))
        chars = [c for r2 in d.get("records", []) if r2.get("kind") in TEXT_KINDS
                 for c in (r2.get("text") or "") if "\u4e00" <= c <= "\u9fff"]
        rare = sum(1 for c in chars if c not in whitelist)
        r["rare_ratio"] = round(rare / max(len(chars), 1), 4)
        if r["tag"] == "熟肉" and r["rare_ratio"] > 0.08:
            r["verdict"] = "rare-chars"

    (DATA / "中文审计.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"{'书':<34}{'段':>7}{'字':>9}{'中':>6}{'假名':>6}{'半角':>6}{'章':>6}{'中章':>6}{'说话人':>7}{'重复':>6}{'生僻':>7}  判定")
    print("-" * 124)
    for r in rows:
        flag = "" if r["verdict"] == "ok" else "  <== " + r["verdict"]
        print(
            f"{r['root'][:33]:<34}{r['records']:>7}{r['chars']:>9}{r['han']:>6.2f}{r['kana']:>6.2f}"
            f"{r['half_kana']:>6}{r['chapters']:>6}{r['zh_chapters']:>6}{r['named_ratio']:>7.2f}"
            f"{r['dup_sentences']:>6}{r.get('rare_ratio', 0):>7.3f}{r.get('script', '?')}  {flag}"
        )
    bad = [r for r in rows if r["verdict"] != "ok"]
    print(f"\n{len(rows) - len(bad)}/{len(rows)} 干净；{len(bad)} 本需要处理")
    for r in bad:
        print(f"  - {r['root']}: {r['verdict']}  中{r['han']:.2f} 半角{r['half_kana']} "
              f"中章{r['zh_chapters']}/{r['chapters']} 生僻{r.get('rare_ratio', 0):.3f}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
