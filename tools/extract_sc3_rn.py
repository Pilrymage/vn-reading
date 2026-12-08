#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""036-Robotics;Notes -- MAGES/5pb SC3 `.msb` glyph text -> book records.

The container work (CPK TOC decryption) was already done in a previous round and
lives in ``engine_cpk.py``; this entry point only consumes the decompressed
``s00.cpk`` payload (308 ``*.msb`` message banks, one per ``*.scx`` script).

Text source choice
------------------
``s00.cpk`` decodes to **traditional Chinese** (the retail zh-TW build: the
``FONT_.bin`` that ships in ``system.cpk`` carries the TW charset, complete with
bopomofo ruby for some glossary entries).  ``s01.cpk`` is the same message banks
painted with the ASCII font and reads as English, so it is ignored -- the user
only counts Chinese as 熟肉.

Chapter layout comes from the script naming: ``RN01``..``RN12`` are the twelve
story chapters, ``_00A``/``_01A``/``_01I`` are the scenes inside a chapter
(``I`` = interlude), so sorting the file names numerically reproduces the
play order the CPK entry table already uses.  ``_TIPS``/``_TWIPO``/``_MAIL``/
``_GEOTAG`` are in-game extras and go to the appendix; ``ZZ``/``ZZZ``/``MACROSYS``/
``MAIN*`` are debug and macro banks with no prose and are skipped.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from emit import write_book            # noqa: E402
from engine_sc3 import FontTable, parse_msb   # noqa: E402

ROOT = "036-Robotics;Notes"
GAME = Path(r"F:\Galgame\_extract\036-Robotics;Notes\ROBOTICS;NOTES ELITE")
WORK = Path(r"F:\sc3work\036")
FONT = WORK / "FONT_.bin"
MSB_DIR = WORK / "msb"


def ensure_inputs() -> None:
    """Pull `s00.cpk` + `FONT_.bin` out of the install on first run.

    Both live inside CRI CPK archives: the 308 `*.msb` message banks are plain
    entries of ``USRDIR\\s00.cpk``, and the glyph table is the entry
    ``FONT_.bin`` of ``system.cpk`` (100,880 B, ``FNTB``).  ``engine_cpk``
    already decrypts the TOC, so nothing else is needed.
    """
    if MSB_DIR.is_dir() and any(MSB_DIR.glob("*.msb")) and FONT.exists():
        return
    from engine_cpk import Cpk

    WORK.mkdir(parents=True, exist_ok=True)
    if not FONT.exists():
        sys_cpk = Cpk(GAME / "system.cpk")
        entry = next(e for e in sys_cpk.entries if e["name"] == "FONT_.bin")
        FONT.write_bytes(sys_cpk.read(entry))
        print(f"  dumped {FONT} ({FONT.stat().st_size} B)")
    if not MSB_DIR.is_dir() or not any(MSB_DIR.glob("*.msb")):
        cpk = Cpk(GAME / "s00.cpk")
        MSB_DIR.mkdir(parents=True, exist_ok=True)
        n = 0
        for entry in cpk.entries:
            if not entry["name"].endswith(".msb"):
                continue
            (MSB_DIR / entry["name"]).write_bytes(cpk.read(entry))
            n += 1
        print(f"  extracted {n} *.msb -> {MSB_DIR}")

STORY = re.compile(r"^RN(\d\d)_(\d\d)([A-Z])_00$")
CJK = r"\u3400-\u9fff\u3005\u3006"
# `FONT_.bin` labels a handful of slots with the wrong codepoint: the slot that
# draws 一 is labelled U+2014 EM DASH (12,012 hits, of which 8,549 are lone and
# 7,167 sit between two CJK chars -- "唯—有興趣", "第—", "—切正常", "稍等—下").
# The real dash in this text is always written as a pair ("——", 1,727 times), so
# a lone dash flanked by CJK is that mislabel and is restored to 一.
DASH_FIX = re.compile(rf"(?<=[{CJK}])—(?!—)(?=[{CJK}])")


def fix_text(text: str) -> str:
    return DASH_FIX.sub("一", text)
EXTRA_PARTS = [
    ("_TIPS", "附錄：ＴＩＰＳ用語集"),
    ("_TWIPO", "附錄：Ｔｗｉｐｏ時間軸"),
    ("_MAIL", "附錄：郵件"),
    ("_GEOTAG", "附錄：地標與資料"),
]
SKIP = re.compile(r"^(ZZ|ZZZ|MACROSYS2?|MAIN\d*|MSTART|CLRFLG|_ANIME|_AR|"
                  r"_Startup|_SYSTEM)_")
STATUS_BANKS = {"_Startup", "_SYSTEM"}


def main() -> int:
    ensure_inputs()
    font = FontTable.load(FONT)
    msb_dir = MSB_DIR

    files: dict[str, list[tuple[tuple, Path]]] = {}
    for p in sorted(msb_dir.glob("*.msb")):
        stem = p.stem
        if SKIP.match(stem):
            continue
        m = STORY.match(stem)
        if m:
            files.setdefault("RN" + m.group(1), []).append(
                ((int(m.group(1)), int(m.group(2)), m.group(3)), p))
        elif stem.split("_")[0] in STATUS_BANKS:
            files.setdefault(stem.split("_")[0], []).append(((0, 0, ""), p))
        else:
            head = "_" + stem.split("_")[1] if stem.startswith("_") else stem.split("_")[0]
            files.setdefault(head, []).append(((0, 0, ""), p))

    records: list[dict] = []
    stats: list[tuple[str, int, int, int]] = []

    def emit_bank(path: Path, as_status: bool = False) -> tuple[int, int, int]:
        msgs = parse_msb(path, font)
        n = c = spk = 0
        for msg in msgs:
            text = fix_text(msg["text"])
            if not text:
                continue
            if as_status:
                records.append({"kind": "status", "speaker": "", "text": text})
            elif msg["speaker"]:
                records.append({"kind": "speech", "speaker": msg["speaker"], "text": text})
                spk += 1
            else:
                records.append({"kind": "narration", "speaker": "", "text": text})
            n += 1
            c += len(text)
        return n, c, spk

    for chap in sorted(files, key=lambda k: (len(k), k)):
        if not chap.startswith("RN"):
            continue
        num = int(chap[2:])
        records.append({"kind": "part", "speaker": "", "text": f"第 {num} 章"})
        n = c = spk = 0
        for _key, path in sorted(files[chap]):
            a, b, d = emit_bank(path)
            n, c, spk = n + a, c + b, spk + d
        stats.append((f"第 {num} 章", n, c, spk))
        records.append({"kind": "pagebreak", "speaker": "", "text": ""})

    for head, title in EXTRA_PARTS:
        if head not in files:
            continue
        records.append({"kind": "part", "speaker": "", "text": title})
        n = c = spk = 0
        for _key, path in sorted(files[head]):
            a, b, d = emit_bank(path)
            n, c, spk = n + a, c + b, spk + d
        stats.append((title, n, c, spk))
        records.append({"kind": "pagebreak", "speaker": "", "text": ""})

    for head in STATUS_BANKS:
        if head not in files:
            continue
        n = c = 0
        for _key, path in sorted(files[head]):
            a, b, _d = emit_bank(path, as_status=True)
            n, c = n + a, c + b
        stats.append((f"status{head}", n, c, 0))

    for title, n, c, spk in stats:
        print(f"  {title:24s} {n:6d} 段 {c:7d} 字  spk={spk}")
    print(f"  TOTAL {sum(s[1] for s in stats)} 段 / {sum(s[2] for s in stats)} 字")

    write_book(
        root=ROOT,
        records=records,
        file="s00.cpk (308 *.msb message banks)",
        codec="sc3-glyph-code -> FONT_.bin FNTB index",
        engine="MAGES/5pb SC3 (CPK + MES/MSB)",
        note=("內容取自 s00.cpk（繁中版，系統字庫 FONT_.bin 為台灣字集）；"
              "s01.cpk 同一批訊息罐頭但走 ASCII 字集，是英文版，未採用。"
              "章節依 RN01–RN12 腳本編號排序；TIPS／Twipo／郵件／地標置於附錄；"
              "ZZ／ZZZ 為除錯腳本、MACROSYS 為巨集庫，無正文故略過。"),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
