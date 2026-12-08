#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extraction entry point for the "misc" package (assorted legacy engines).

Run one title at a time:

    python extract_misc.py 101

Every backend is a pure-Python reader under `tools/engine_misc_*.py`; this file
only orchestrates: find the archives, hand them to the right decoder, order the
records, and end in `emit.write_book`.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from emit import write_book  # noqa: E402

EXTRACT = Path(r"F:\Galgame\_extract")

# --------------------------------------------------------------------------- helpers

CTRL_TAG = re.compile(r"\\[a-zA-Z]{1,3}\[[^\]]*\]|\\[a-zA-Z]{1,2}")
RUBY = re.compile(r"≪([^≫／]*)(?:／[^≫]*)≫")


def clean(text: str) -> str:
    """Strip inline engine markup that leaks into the visible string."""
    t = text.replace("\r\n", "\n")
    t = RUBY.sub(r"\1", t)            # ≪漢字／かんじ≫ ruby -> 漢字
    t = CTRL_TAG.sub("", t)
    t = t.replace("\\n", "").replace("\\p", "").replace("\\c", "").replace("\\u", "")
    t = re.sub(r"[ \t]+", " ", t)
    return t.strip()


def usable(text: str) -> bool:
    """Reject runs that are really binary noise or pure identifiers."""
    if len(text) < 4:
        return False
    kana = sum(1 for c in text if "\u3040" <= c <= "\u30ff")
    han = sum(1 for c in text if "\u4e00" <= c <= "\u9fff")
    if kana + han < 2:
        return False
    if "\ufffd" in text:
        return False
    # identifier-looking strings (es.FOO.BAR, file paths) are not prose
    if re.fullmatch(r"[A-Za-z0-9_.\\/:#\-]+", text):
        return False
    return True


def natural_key(name: str):
    return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", name)]


# --------------------------------------------------------------------- maggot baits

def maggot_baits() -> int:
    """101-Maggot Baits — YU-RIS: `bn.ypf` holds `ysbin\\yst*.ybn` (YSTB)."""
    from engine_misc_yuris import read_index, read_entry
    from engine_misc_ystb import CommandList, Ystb, extract_lines

    root = "101-Maggot Baits"
    pac = EXTRACT / root / "Maggotbaits" / "pac"
    info, entries = read_index(pac / "bn.ypf")
    blob = info["blob"]
    by_name = {e.name: e for e in entries}
    cmds = CommandList(read_entry(blob, by_name["ysbin\\ysc.ybn"]))
    # yst_list.ybn maps script index -> original .txt path; use it for part names
    titles = _ystl_paths(read_entry(blob, by_name["ysbin\\yst_list.ybn"]))

    scripts = [e for e in entries if re.fullmatch(r"ysbin\\yst\d+\.ybn", e.name, re.I)]
    scripts.sort(key=lambda e: natural_key(e.name))
    records: list[dict] = []
    for e in scripts:
        try:
            script = Ystb(read_entry(blob, e))
        except ValueError:
            continue
        lines = [r for r in extract_lines(script, cmds) if usable(clean(r["text"]))]
        if not lines:
            continue
        stem = Path(e.name.replace("\\", "/")).stem
        label = titles.get(stem)
        if label:
            label = Path(label.replace("\\", "/")).stem
        records.append({"kind": "part", "speaker": "", "text": label or stem})
        for r in lines:
            records.append({"kind": r["kind"], "speaker": r["speaker"], "text": clean(r["text"])})
    write_book(
        root=root, records=records, file="pac/bn.ypf", codec="cp932",
        engine="yuris", title="Maggotbaits",
        note="YSTB 0x1E1；汉化补丁只替换 exe+视频，包内无中文剧本 -> 生肉",
    )
    return 0


def _ystl_paths(data: bytes) -> dict[str, str]:
    import struct

    if data[:4] != b"YSTL":
        return {}
    n = struct.unpack("<I", data[8:12])[0]
    at, out = 12, {}
    for _ in range(n):
        idx, plen = struct.unpack("<II", data[at:at + 8])
        at += 8
        path = data[at:at + plen].decode("cp932", "replace")
        at += plen + 8 + 12
        out[f"yst{idx:05d}"] = path
    return out


# ------------------------------------------------------------------- narcissu

# Majiro stores strings as cp932 for the Japanese release and as **GBK** for the
# Chinese fan patch, so the decoder has to pick per archive.
def narcissu() -> int:
    """098-Narcissu — Majiro: `update.arc` is the GBK fan-translation.

    The Japanese original lives in `scenario.arc` (cp932); the patch rar ships a
    replacement `update.arc` with 278 entries (122 .mjo + images).  Prefer the
    Chinese one — it is what the player runs via `水仙3rd.exe`.
    """
    from engine_misc_majiro import Mjo, disassemble, read_arc

    root = "098-Narcissu"
    base = EXTRACT / root / "Narcissu 3rd"
    src = base / "update.arc"
    blob = src.read_bytes()
    entries = read_arc(blob)

    records: list[dict] = []
    for e in entries:
        if not e.name.lower().endswith(".mjo"):
            continue
        script = Mjo(blob[e.offset:e.offset + e.size])
        script.decrypt()
        lines: list[str] = []
        for ins in disassemble(script.bytecode()):
            if ins.op != 0x840 or not ins.raw:
                continue
            lines.append(_punctuate(_decode_cn(ins.raw)))
        lines = [s for s in (_clean_cn(x) for x in lines) if usable(s)]
        if len(lines) < 3:
            continue
        records.append({"kind": "part", "speaker": "", "text": Path(e.name).stem})
        for s in lines:
            records.append(_split_pair(s))
    write_book(
        root=root, records=records, file="update.arc", codec="gbk",
        engine="majiro", title="Narcissu 3rd",
        note="风铃汉化组 V2 中文补丁（update.arc，GBK）；MajiroObjX 用 CRC32 LUT 解异或",
    )
    return 0


CN_PUNCT = set("「」『』…—、。！？：；（）“”·")


def _decode_cn(raw: bytes) -> str:
    """Decode one string from the Chinese patch, preferring natural output.

    The patch is GBK but not uniformly: narration is double-byte GBK, while
    quoted lines reuse cp932 punctuation bytes (0x81 0x75 -> 「).  Strict GBK
    always succeeds while cp932 fails on ~1/3 of the lines, so the rule is:
    GBK by default, cp932 only when it holds up and yields more CJK text.
    """
    gbk = raw.decode("gbk", "replace") if _strict(raw, "gbk") else None
    try:
        sjis = raw.decode("cp932")
    except UnicodeDecodeError:
        sjis = None
    if sjis is not None:
        ascii_ok = all(32 <= x < 127 for x in raw)
        if ascii_ok or _cjk(sjis) > (_cjk(gbk) if gbk else 0):
            return sjis
    if gbk is not None:
        return gbk
    return raw.decode("gbk", "replace")


def _strict(raw: bytes, enc: str) -> bool:
    try:
        raw.decode(enc)
        return True
    except UnicodeDecodeError:
        return False


def _cjk(s: str) -> int:
    return sum(1 for c in s if "\u4e00" <= c <= "\u9fff" or c in CN_PUNCT)


# cp932 bytes that survived into the GBK stream, and what the author meant
_PUNCT_FIX = {
    "乽": "「", "乿": "」",          # 0x81 0x75 / 0x81 0x76
    "\u3000": " ",
}


def _punctuate(s: str) -> str:
    for bad, good in _PUNCT_FIX.items():
        s = s.replace(bad, good)
    s = s.replace("，", "，").replace("、", "、")
    return re.sub(r"\s{2,}", " ", s).strip()


def _clean_cn(s: str) -> str:
    t = s.replace("\r\n", "\n")
    t = CTRL_TAG.sub("", t)
    t = t.replace("\\n", "").replace("\\p", "").replace("\\c", "").replace("\\u", "")
    t = re.sub(r"[ \t　]+", " ", t)
    return t.strip()


def _split_pair(s: str) -> dict:
    m = re.match(r"^([^「『\n]{1,16})[「『](.+)[』」]$", s, re.S)
    if m:
        return {"kind": "speech", "speaker": m.group(1).strip(), "text": m.group(2).strip()}
    return {"kind": "narration", "speaker": "", "text": s}


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    which = sys.argv[1]
    fn = {"101": maggot_baits, "098": narcissu}.get(which)
    if fn is None:
        raise SystemExit(f"no backend for {which}")
    raise SystemExit(fn())

