#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Raging Loop (Unity) extractor.

Text lives in ``ragingloop_Data/resources.assets`` as 112 ``TextAsset`` objects
(two per scenario: the Japanese original and the 黄泉汉化之宴 Chinese one).

The Chinese patch cannot be shipped: every hanzi in it is a *glyph-level*
substitution (see ``engine_unity_ragingloop.py`` for the measurements), so the
book is built from the Japanese original and tagged 生肉.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from emit import write_book  # noqa: E402
from engine_unity_ragingloop import dump, judge  # noqa: E402

ROOT = "030-Raging Loop"
BASE = Path(r"F:\Galgame\_extract\030-Raging Loop\レイジングループ")

# scenario files in story order (chapter name -> display title)
CHAPTERS = [
    ("scenario01_start", "第一章 教程"),
    ("scenario02_victim", "第二章 牺牲者"),
    ("scenario03_chiemi", "第三章 千惠美"),
    ("scenario04_immigrate", "第四章 移民"),
    ("scenario05_rikako", "第五章 理佳子"),
    ("scenario06_haru", "第六章 春"),
    ("scenario07_last", "第七章 最终"),
    ("scenario08_bad", "第八章 BAD END"),
]
EXTRA = ["extra01_haruchie", "extra02_kiyorika", "extra03_hisayasu",
         "extra04_chikaharu", "extra05_mitsuji"]

# script commands on their own line
CMD = re.compile(r"^#")
SCRIPT_CMD = re.compile(r"^#(MesName|Select|Jump|L|If|EndIf|Cmp\w|Flag\w|Img\w|Bgm|Wipe\w|Sound\w|Data|Analytics|Trophy|Chart|Save|Load|C|S)\b")
MESNAME = re.compile(r"^#MesName\(([^)]*)\)")
INLINE = re.compile(r"%[a-zA-Z0-9_]+")
# ruby annotation: 李花子{りかこ} -> 李花子
RUBY = re.compile(r"\{[^{}]*\}")


def pick(pairs: list[tuple[str, str, dict]], name: str) -> str | None:
    """Choose the JP (kana-rich, not glyph-garbled) copy of a TextAsset."""
    cands = [(t, st) for nm, t, st in pairs if nm == name]
    if not cands:
        return None
    # prefer real Japanese: kana present, and not the glyph-substituted copy
    ok = [(t, st) for t, st in cands if st["kana"] > 0]
    if ok:
        return max(ok, key=lambda x: x[1]["kana"])[0]
    return max(cands, key=lambda x: x[1]["chars"])[0]


def parse_scenario(text: str) -> list[dict]:
    """Parse one scenario TextAsset.

    The script hard-wraps long lines at the text-box width, so consecutive
    bare lines inside one message are joined into a single record instead of
    being emitted as fragments.
    """
    recs: list[dict] = []
    speaker = ""
    in_str = False
    buf: list[str] = []
    buf_kind = ""
    buf_spk = ""

    def flush() -> None:
        nonlocal buf
        if not buf:
            return
        joined = "".join(buf)
        joined = re.sub(r"\s+", " ", joined).strip()
        if len(joined) >= 2:
            recs.append({"kind": buf_kind, "speaker": buf_spk, "text": joined})
        buf = []

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            flush()
            continue
        m = MESNAME.match(line)
        if m:
            flush()
            speaker = m.group(1).strip()
            continue
        if line.startswith("#"):
            flush()
            continue
        line = INLINE.sub("", line)
        line = RUBY.sub("", line)
        line = line.replace("\u3000", " ").strip()
        if len(line) < 2:
            continue
        if not re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", line):
            continue
        if line.startswith("「"):
            flush()
            in_str = True
            body = line.strip("「」")
            kind, spk = ("speech", speaker) if speaker else ("narration", "")
            buf, buf_kind, buf_spk = [body], kind, spk
        elif in_str:
            # continuation of an open quote
            closed = line.endswith("」")
            buf.append(line.rstrip("」"))
            if closed:
                in_str = False
                flush()
        else:
            if buf and buf_kind == "narration":
                buf.append(line)
            else:
                flush()
                buf, buf_kind, buf_spk = [line], "narration", ""
    flush()
    return recs


def main() -> None:
    # the JP original lives in the patch's own 原版备份; the patched container
    # has 64 of its TextAsset objects truncated, so it cannot be read whole
    src = BASE / "黄泉汉化之宴" / "Raging Loop" / "补丁" / "原版备份" / "resources.assets"
    pairs = dump(str(src))
    records: list[dict] = []
    for stem, title in CHAPTERS:
        text = pick(pairs, stem)
        if not text:
            print(f"  !! missing {stem}")
            continue
        records.append({"kind": "part", "speaker": "", "text": title})
        got = parse_scenario(text)
        records.extend(got)
        print(f"  {stem:<22} {len(got):>6} records")
    records.append({"kind": "part", "speaker": "", "text": "外传"})
    for stem in EXTRA:
        text = pick(pairs, stem)
        if not text:
            continue
        records.append({"kind": "section", "speaker": "", "text": stem})
        got = parse_scenario(text)
        records.extend(got)
        print(f"  {stem:<22} {len(got):>6} records")

    write_book(
        root=ROOT,
        records=records,
        file="ragingloop_Data/resources.assets",
        codec="utf-8",
        engine="unity-textasset",
        title="レイジングループ",
        note="Unity TextAsset（原版日文）；黄泉汉化之宴补丁为字形级替换乱码，无法还原，未采用。",
    )


if __name__ == "__main__":
    main()
