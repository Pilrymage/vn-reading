#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Hapymaher (CPZ5 / CMVS, Purple Software) `.ps3` script text extractor.

What the data actually is (verified 2026-11-29 against
``F:\\Galgame\\_extract\\026-Hapymaher\\ハピメア\\mai\\sc\\*.ps3``):

* 151 loose ``mai/sc/*.ps3`` files, 41 688 797 bytes total.  Header is
  ``"PS2A0\\0\\0\\0"`` + u32 + u32 checksum + u32 + u32, then bytecode.
* The **text heap is the tail of the file**: a run of CP932 NUL-terminated
  strings, every entry padded with NULs to a 4-byte boundary, ending exactly
  at EOF.  The heap also contains resource names (``main.ps3``,
  ``select_chip.pb3``, ``**z3a.pb3``) which are skipped.
* A dialogue record is two entries: a short speaker name (``透``, ``咲`` …)
  followed by the line, which always starts with an ideographic space
  ``U+3000`` (bytes ``81 40``).  Lines without a speaker start with ``「``
  or plain text and are narration.
* **The game is Japanese**: 797 030 kana across the 151 files and zero GBK
  Chinese markers.  The ``汉化补丁备份.rar`` patch is a no-op for the
  scenario -- all 151 of its ``mai/sc/*.ps3`` plus ``mai/pic/*``,
  ``word.mai``, ``mai.dll``, ``cmvs32.exe`` are byte-identical to the
  install; only ``cmvs32_cn.exe`` differs and it contains no Chinese text.
  So this book is a 生肉 (Japanese) extraction, and that is reported as such.

API::

    from extract_hapymaher import iter_ps3_records
    for rec in iter_ps3_records(path):
        rec  # {"kind": "speech"|"narration"|"text"|"section", "speaker": str, "text": str}
"""
from __future__ import annotations

import glob
import re
from pathlib import Path

# C0 controls we never expect inside a text string (tab/comma are fine but rare)
_BAD = bytes(b for b in range(0x20) if b not in (0x00, 0x09))

RESOURCE_NAME = re.compile(r"^[\x20-\x7e]{1,64}\.(ps3|pb3|mai|ogg|wav|dat|cpz|txt|pb2)$", re.I)
ASCII_ONLY = re.compile(r"^[\x20-\x7e]*$")
JP = re.compile(r"[\u3000-\u303f\u3040-\u30ff\u4e00-\u9fff\uff00-\uffef]")


def _valid_string(raw: bytes) -> bool:
    if not raw:
        return False
    if any(b in _BAD for b in raw):
        return False
    try:
        raw.decode("cp932")
    except UnicodeDecodeError:
        return False
    return True


def find_heap_start(data: bytes) -> int:
    """Start of the CP932 string heap at the tail of a ps3 file.

    The bytecode section in front of the heap is full of C0 control bytes
    (0x01-0x0F opcodes); the heap contains nothing below 0x20 except NUL.
    So the heap starts right after the last control byte, snapped forward to
    the next 4-byte-aligned string start.
    """
    n = len(data)
    last_bad = -1
    for i, b in enumerate(data):
        if b < 0x20 and b != 0 and b != 0x09:
            last_bad = i
    if last_bad < 0:
        return 0
    p = last_bad + 1
    e = data.find(b"\x00", p)
    while e >= 0 and not _valid_string(data[p:e]):
        p = e + 1
        while p < n and data[p] == 0:
            p += 1
        e = data.find(b"\x00", p)
    while p < n and data[p] == 0:
        p += 1
    return p


def iter_entries(data: bytes, start: int):
    """Yield raw byte strings of the heap, in file order."""
    i = start
    n = len(data)
    while i < n:
        e = data.find(b"\x00", i)
        if e < 0:
            break
        yield i, data[i:e]
        i = e + 1
        while i < n and data[i] == 0:
            i += 1


def iter_ps3_records(path: str | Path):
    data = Path(path).read_bytes()
    start = find_heap_start(data)
    if start >= len(data):
        return
    names: list[str] = []
    text_at: list[int] = []
    entries = []
    for off, raw in iter_entries(data, start):
        if not raw:
            continue
        try:
            s = raw.decode("cp932")
        except UnicodeDecodeError:
            continue
        entries.append((off, s))

    # ---- classify -------------------------------------------------------
    # Layout is [speaker-name][line] pairs: a 1-10 char pure-Japanese entry
    # with no punctuation is a name and is consumed by the line after it.
    def is_name(s: str) -> bool:
        if not (1 <= len(s) <= 10):
            return False
        if ASCII_ONLY.match(s) or "　" in s or " " in s:
            return False
        if not all("\u3040" <= ch <= "\u9fff" or ch in "ー・" for ch in s):
            return False
        return not any(ch in s for ch in "。、，．「」『』…―—！？!?,.")

    out: list[dict] = []
    for _off, s in entries:
        if RESOURCE_NAME.match(s) or ASCII_ONLY.match(s):
            continue
        if not JP.search(s):
            continue
        if is_name(s):
            # the speaker label FOLLOWS its line: back-fill the most recent
            # quoted line that has no speaker yet
            for r in reversed(out):
                if r["kind"] == "speech" and not r["speaker"]:
                    r["speaker"] = s
                    break
            continue
        body = s[1:] if s.startswith("　") else s
        body = body.strip()
        if not body:
            continue
        if body.startswith(("―", "—", "-", "＊", "◆", "■")):
            head = body.strip("-―—＊◆■ ").strip()
            # only real headings: short and not a sentence
            if len(head) <= 24 and not head.endswith(("。", "！", "？", "」")):
                out.append({"kind": "section", "speaker": "", "text": head})
                continue
            body = head
        if s.startswith(("「", "『", "（")):
            out.append({"kind": "speech", "speaker": "", "text": body})
        else:
            out.append({"kind": "narration", "speaker": "", "text": body})
    yield from out


GROUPS = [
    ("sky", "共通線 / 本編"), ("sza", "有栖ルート"), ("szk", "ルートK"),
    ("szm", "ルートM"), ("szs", "咲ルート"), ("szy", "弥生ルート"),
    ("sir", "幕間"), ("autodemo", "デモ"), ("cdemo", "デモ"),
]
KANA = re.compile(r"[\u3040-\u30ff]")
CJK = re.compile(r"[\u4e00-\u9fff]")


def is_chinese_only(text: str) -> bool:
    """The heap also carries a lossy Chinese block (no kana, >=3 han)."""
    return not KANA.search(text) and len(CJK.findall(text)) >= 3


def build_book(script_dir: str | Path, root: str = "026-Hapymaher") -> Path:
    """Extract the Japanese block of every ps3 into one book."""
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from emit import write_book

    files = sorted(glob.glob(str(Path(script_dir) / "*.ps3")))
    if not files:
        raise SystemExit(f"no .ps3 under {script_dir}")

    def stem(p: str) -> str:
        return Path(p).stem

    used: set[str] = set()
    recs: list[dict] = []
    dropped = 0
    for pref, label in GROUPS:
        grp = [f for f in files if stem(f).startswith(pref) and f not in used]
        if not grp:
            continue
        recs.append({"kind": "part", "speaker": "",
                     "text": f"{label}（{len(grp)} シーン）"})
        for f in grp:
            used.add(f)
            recs.append({"kind": "section", "speaker": "", "text": stem(f)})
            for r in iter_ps3_records(f):
                if r["kind"] in ("speech", "narration", "text", "section") and is_chinese_only(r["text"]):
                    dropped += 1
                    continue
                recs.append(r)
    for f in files:
        if f not in used:
            recs.append({"kind": "section", "speaker": "", "text": stem(f)})
            recs.extend(iter_ps3_records(f))
    print(f"dropped lossy-CN records: {dropped}")
    return write_book(
        root=root, records=recs, file="mai/sc/*.ps3 (151 files)",
        codec="cp932", engine="cmvs-cpz5", tag="生肉",
        note=("生肉（日文）。151 个 mai/sc/*.ps3 的文本堆里日文块与汉化中文块交错："
              "日文块是原文 CP932；中文块是汉化补丁把简体中文塞进 CP932 字库的有损替换"
              "（结->樟、这->陳、没->鎮、动->鴛、电->資，实测错字率 15-25%），"
              "未达『通顺中文』，故只收日文块。汉化补丁 rar 除 cmvs32_cn.exe 外全部文件与本体 MD5 全等。"),
    )


if __name__ == "__main__":
    import sys

    if len(sys.argv) > 1 and sys.argv[1] == "--build":
        d = sys.argv[2] if len(sys.argv) > 2 else r"F:\Galgame\_extract\026-Hapymaher\ハピメア\mai\sc"
        print(build_book(d))
    else:
        for p in sys.argv[1:]:
            recs = list(iter_ps3_records(p))
            print(f"== {p}  {len(recs)} records")
            for r in recs[:15]:
                print(f"   {r['kind']:9} {r['speaker']:8} {r['text'][:60]}")
