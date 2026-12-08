#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""11 Eyes (Lass, KiriKiri2) — extract the CHS scenario into emit records.

Content chain (all three layers proven, see data/engine_trials/kirikiri2.json):

  index   plain KiriKiri2 XP3, real UTF-16 filenames, `adlr` = adler32
  content CXDEC/EarlyDynamicXcode, hash = the `adlr` value, control block taken
          from the汉化补丁's own `补丁\\解密补丁\\xp3filter.tjs` (4096 raw bytes)
  script  `scenario\\NNN.txt` = Lass KAG dialect, UTF-16LE

Line grammar used here (survey: 20,613 quoted lines / 410 files):

  *label|标题        first one per file -> section
  【ゆか/由佳】        speaker; after the "/" is the Chinese name
  「……」             speech with the current speaker
  [seladd text="…"]  choice
  ;…  ;//…  [cmd …]  dropped (comments / engine commands)
  anything else      narration
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

TOOLS = Path(r"D:\github\vn-reading\tools")
sys.path.insert(0, str(TOOLS))

from emit import write_book  # noqa: E402

CACHE = Path(os.environ.get("TEMP", ".")) / "kkz_cache" / "11eyes"

_SPEAKER = re.compile(r"^【(.+?)】$")
_LABEL = re.compile(r"^\*(.+?)(?:\|(.*))?$")
_SELADD = re.compile(r'\[seladd\b[^\]]*?text\s*=\s*"([^"]*)"', re.I)
_RUBY = re.compile(r"\[(?:r|ruby)\b[^\]]*?\]", re.I)
_INLINE_TAG = re.compile(r"\[(?:l|r|lr|p|br|改ページ|wait)\b[^\]]*?\]", re.I)
_ANY_TAG = re.compile(r"\[[^\[\]]{0,80}\]")
_KANA = re.compile(r"[\u3040-\u30ff]")
_CJK = re.compile(r"[\u3400-\u9fff]")


def clean(text: str) -> str:
    text = _RUBY.sub("", text)
    text = _INLINE_TAG.sub("", text)
    text = _ANY_TAG.sub("", text)
    text = text.replace("\u3000", " ").strip()
    return text.strip(" 　\t")


def is_japanese(text: str) -> bool:
    """Untranslated leftovers: Chinese prose has no kana at all."""
    if not text:
        return False
    return len(_KANA.findall(text)) / len(text) > 0.20


def speaker_of(raw: str) -> str:
    name = raw.strip()
    if "/" in name:
        name = name.split("/")[-1]
    return name.strip()


def parse_file(path: Path) -> tuple[list[dict], dict]:
    raw = path.read_bytes()
    text = raw.decode("utf-16-le", "replace").lstrip("\ufeff")
    recs: list[dict] = []
    speaker = ""
    seen_title = False
    stats = {"quote": 0, "plain": 0, "choice": 0, "dropped": 0}
    for line in text.splitlines():
        s = line.strip().lstrip("\ufeff")
        if not s:
            continue
        if s.startswith((";//", "//", ";", "＃", "#")):
            stats["dropped"] += 1
            continue
        m = _SELADD.search(s)
        if m:
            opt = clean(m.group(1))
            if opt:
                recs.append({"kind": "choice", "speaker": "", "text": opt})
                stats["choice"] += 1
            continue
        if s.startswith("*"):
            m = _LABEL.match(s)
            title = clean(m.group(2) or "") if m else ""
            if title and not seen_title:
                recs.append({"kind": "section", "speaker": "", "text": title})
                seen_title = True
            continue
        if s.startswith("["):
            stats["dropped"] += 1
            continue
        m = _SPEAKER.match(s)
        if m:
            speaker = speaker_of(m.group(1))
            continue
        if s[0] in "「『（(" or s[0] == "“":
            body = clean(s.strip("「」『』“”"))
            if body and not is_japanese(body):
                recs.append({"kind": "speech", "speaker": speaker, "text": body})
                stats["quote"] += 1
            else:
                stats["dropped"] += 1
            continue
        body = clean(s)
        if not body:
            stats["dropped"] += 1
            continue
        if is_japanese(body):
            stats["dropped"] += 1
            continue
        recs.append({"kind": "narration", "speaker": "", "text": body})
        stats["plain"] += 1
    return recs, stats


def file_key(p: Path) -> tuple[int, str]:
    digits = re.sub(r"\D", "", p.stem)
    return (int(digits) if digits else 999999, p.stem)


def main() -> int:
    files = sorted((p for p in CACHE.glob("*") if p.is_file()), key=file_key)
    if not files:
        print("no cached files; run extract_kkz_cache.py 11eyes", flush=True)
        return 1
    records: list[dict] = []
    tot = {"quote": 0, "plain": 0, "choice": 0, "dropped": 0}
    for i, p in enumerate(files):
        recs, st = parse_file(p)
        if not recs:
            continue
        if i:
            records.append({"kind": "pagebreak", "speaker": "", "text": ""})
        records.extend(recs)
        for k in tot:
            tot[k] += st[k]
    chars = sum(len(r["text"]) for r in records)
    cjk = sum(len(_CJK.findall(r["text"])) for r in records)
    print(f"files={len(files)} records={len(records)} chars={chars} cjk={cjk} ({cjk/max(1,chars):.1%})")
    print(f"  quote={tot['quote']} plain={tot['plain']} choice={tot['choice']} dropped={tot['dropped']}")
    for r in records[:6]:
        print("   ", r["kind"], r["speaker"], r["text"][:50])
    write_book(
        root="068-11 Eyes",
        records=records,
        file="补丁/解密补丁/11eyes_chs.xp3",
        codec="utf-16le",
        engine="kirikiri",
        note=(
            "内容层 CXDEC(EarlyDynamicXcode) 用汉化补丁自带 xp3filter.tjs 的 4096B 控制块 + "
            "adler32 作为 hash 还原；中文取自 11eyes_chs.xp3 的 scenario/*.txt（樱空/汉化组简体）"
        ),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
