#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""KiriKiriZ `.scn` (PSB) -> book records, for 9-nine-はるいろ and ATRI.

Content chain proven on disk (see data/engine_trials/kirikiri2.json):

1. XP3 layer: **not** encrypted.  `xp3brute inspect` says `plain=true` for both
   archives and `engine_kirikiri_xp3z.read_entry()` returns the stored bytes
   unchanged, so the whole "CXDEC 内容层" blocker was a red herring: what is
   encrypted is the `.scn` payload itself.
2. `.scn` layer: two CXDEC regions with **one constant byte per region**:
       mask1 = raw[0] ^ 'P'                      (proven: raw becomes `PSB\0` + ver 3)
       region1 = [0, boundary)                   with mask1
       region2 = [boundary, EOF)                 with mask2
       boundary = (adler32_from_index & 0x1EB) + 0x1EF     (508..1003)
   mask2 is recovered per file by brute force over the tail slice (256 tries,
   16 KB sample) — it is mask1 ^ 0x92 for every ATRI file we tested.
3. Inside PSB the script strings sit in the trailing UTF-8 pool, one string per
   run: ATRI ships **简体 + 繁體 + 日本語** in the same pool (official multi-language
   build), 9-nine is Japanese-only.  We classify per string and keep the
   preferred language slot.
"""
from __future__ import annotations

import os
import re
import sys
from collections import Counter
from pathlib import Path

TOOLS = Path(r"D:\github\vn-reading\tools")
sys.path.insert(0, str(TOOLS))

from emit import write_book  # noqa: E402
from engine_cxdec_scn import PSB_MAGIC  # noqa: E402

CACHE = Path(os.environ.get("TEMP", ".")) / "kkz_cache"

_KANA = re.compile(r"[\u3040-\u30ff]")
_HAN = re.compile(r"[\u3400-\u9fff]")
_TAG = re.compile(r"\[[^\[\]]{0,120}\]")
_RUN = re.compile(rb"(?:[^\x00-\x1f]){4,}")

SIMP = set("这个们来时候过说为个后发现实关开间题对应样让觉边还进义体别东华国学点么无电语头长门问闻风飞马鸟龙龟齿见观规亲爱气书车门东")
TRAD = set("這個們來時候過說為個後發現實關開間題對應樣讓覺邊還進義體別東華國學點麼無電語頭長門問聞風飛馬鳥龍龜齒見觀規親愛氣書車門東")


def log(msg: str) -> None:
    print(msg, flush=True)


# --------------------------------------------------------------------------
def unmask(raw: bytes) -> tuple[bytes, int] | None:
    if len(raw) < 16:
        return None
    key = raw[0] ^ PSB_MAGIC[0]
    for i in (1, 2, 3):
        if raw[i] ^ key != PSB_MAGIC[i]:
            return None
    return bytes(b ^ key for b in raw), key


def cjk_count(text: str) -> int:
    return sum(1 for c in text if "\u3040" <= c <= "\u9fff")


def kana_count(text: str) -> int:
    return sum(1 for c in text if "\u3040" <= c <= "\u30ff")


def text_score(text: str) -> int:
    """Quality proxy for a decoded string pool.

    Hiragana is decisive for Japanese and — unlike full-width katakana — it only
    appears when the CP932 bytes are really text (0x82 0x9F..0xF1).  Half-width
    katakana is the signature of a *wrong* CP932 key, so it is penalised, as is
    U+FFFD.
    """
    hira = sum(1 for c in text if "\u3040" <= c <= "\u309f")
    half = sum(1 for c in text if "\uff61" <= c <= "\uff9f")
    return hira * 4 + cjk_count(text) - half * 4 - 4 * text.count("\ufffd")


ENCODINGS = ("utf-8", "cp932")


def decode_best(blob: bytes) -> tuple[str, str]:
    """Pick the string-pool encoding: ATRI ships UTF-8, 9-nine ships CP932."""
    best: tuple[str, int, str] | None = None
    for enc in ENCODINGS:
        text = blob.decode(enc, "replace")
        score = text_score(text)
        if best is None or score > best[1]:
            best = (enc, score, text)
    assert best is not None
    return best[0], best[2]


def recover(file_bytes: bytes, adler: int) -> tuple[bytes, int, int, int] | None:
    """Two-region CXDEC unmask. Returns (plain, mask1, mask2, boundary)."""
    got = unmask(file_bytes)
    if got is None:
        return None
    plain, m1 = got
    boundary = (adler & 0x1EB) + 0x1EF
    if boundary >= len(plain):
        return plain, m1, m1, len(plain)
    # The string pool is not always the trailing 32 KB (9-nine interleaves chunk
    # tables after it), so score several slices near the end and let the best
    # window decide.  Kana are weighted: a CP932 pool misread as UTF-8 still
    # yields plenty of kanji, but (almost) no kana.
    slices = []
    for start in (len(plain) - 8192, len(plain) - 65536, len(plain) - 262144):
        s = max(boundary, start)
        if s < len(plain) - 1024:
            slices.append(plain[s : s + 8192])
    if not slices:
        return plain, m1, m1, boundary
    best: tuple[int, int] | None = None
    for k2 in range(256):
        score = 0
        for sl in slices:
            raw = bytes(b ^ m1 ^ k2 for b in sl)
            for enc in ENCODINGS:
                cand = text_score(raw.decode(enc, "ignore"))
                if cand > score:
                    score = cand
        if best is None or score > best[1]:
            best = (k2, score)
    assert best is not None
    m2 = best[0]
    out = plain[:boundary] + bytes(b ^ m1 ^ m2 for b in plain[boundary:])
    return out, m1, m2, boundary


# --------------------------------------------------------------------------
def classify(text: str) -> str:
    """'simp' | 'trad' | 'neutral' | 'jp' | 'noise'."""
    if text.count(":") >= 2:  # e.g. 眉1:目1:口1 face-table
        return "noise"
    half = sum(1 for c in text if "\uff61" <= c <= "\uff9f")
    if half > max(1, len(text) * 0.10):  # wrong-key CP932 soup
        return "noise"
    kana = len(_KANA.findall(text))
    han = len(_HAN.findall(text))
    if han + kana < 2:
        return "noise"
    if kana and kana > max(1, (han + kana) * 0.15):
        return "jp"
    simp = sum(1 for c in text if c in SIMP)
    trad = sum(1 for c in text if c in TRAD)
    if simp > trad:
        return "simp"
    if trad > simp:
        return "trad"
    return "neutral"


def clean(text: str) -> str:
    text = _TAG.sub("", text)
    text = text.replace("\ufffd", "").replace("\u3000", " ")
    return text.strip()


def strings_of(plain: bytes) -> list[str]:
    """Decode the payload with the pool's own encoding, then cut printable runs.

    Cutting runs out of raw bytes would split multi-byte sequences at the run
    boundary; decoding first keeps every CJK character intact.
    """
    _, text = decode_best(plain)
    out: list[str] = []
    for m in re.finditer(r"[^\x00-\x1f]{4,}", text):
        run = m.group()
        if run.count("\ufffd") > max(1, len(run) * 0.1):
            continue
        out.append(run)
    return out


def kind_of(text: str) -> str:
    t = text.lstrip()
    if t.startswith(("「", "『", "（", "(")):
        return "speech"
    return "narration"


# --------------------------------------------------------------------------
def build(tag: str, root: str, keep: set[str], note: str) -> None:
    d = CACHE / tag
    files = sorted(p for p in d.glob("*.raw"))
    log(f"## {root}: {len(files)} cached scripts")
    records: list[dict] = []
    cls_tot: Counter[str] = Counter()
    seen: set[str] = set()
    bad = 0
    for i, p in enumerate(files):
        data = p.read_bytes()
        nl = data.index(b"\n")
        adler = int(data[: nl].decode().split()[0], 16)
        blob = data[nl + 1 :]
        got = recover(blob, adler)
        if got is None:
            bad += 1
            continue
        plain, m1, m2, boundary = got
        strings = strings_of(plain)
        chapter = p.name.split(".")[0]
        recs: list[dict] = []
        for s in strings:
            text = clean(s)
            if not text:
                continue
            cls = classify(text)
            cls_tot[cls] += 1
            if cls not in keep:
                continue
            if text in seen:
                continue
            seen.add(text)
            recs.append({"kind": kind_of(text), "speaker": "", "text": text})
        if len(recs) < 5:
            bad += 1
            continue
        if records:
            records.append({"kind": "pagebreak", "speaker": "", "text": ""})
        records.append({"kind": "section", "speaker": "", "text": chapter})
        records.extend(recs)
        if (i + 1) % 10 == 0:
            log(f"   {i+1}/{len(files)} files, {len(records)} recs")
    chars = sum(len(r["text"]) for r in records)
    log(f"   classes: {dict(cls_tot)}   unmask_fail={bad}")
    log(f"   -> {len(records)} records, {chars} chars")
    if len(records) < 20:
        log("   !! too few records, not writing")
        return
    write_book(
        root=root,
        records=records,
        file=("vol1.xp3" if tag == "atri" else "data.xp3"),
        codec="utf-8",
        engine="kirikiri",
        note=note,
    )


GAMES = {
    "atri": dict(
        root="094-Atri My Dear Moments",
        keep={"simp", "neutral"},
        note=(
            "XP3 内容层未加密；.scn 自带两段常量 XOR（第二段密钥按尾部样本暴力恢复，"
            "边界=(adler&0x1EB)+0x1EF）。字符串池同时含简/繁/日三语，按语言位择优取简体"
        ),
    ),
    "nine": dict(
        root="069-9 Nine",
        keep={"jp"},
        note=(
            "XP3 内容层未加密；.scn 两段常量 XOR（k1=raw[0]^'P'，k2 按尾部采样暴力恢复，"
            "边界=(adler&0x1EB)+0x1EF），字符串池为 CP932。汉化补丁 nine_haruiro_CHS.exe "
            "是 Enigma Protector 壳（.enigma1 raw 41MB），中文脚本取不出，故抽原文日文=生肉"
        ),
    ),
}


def main(argv: list[str]) -> int:
    which = argv[1] if len(argv) > 1 else "atri"
    if which == "both":
        for k, cfg in GAMES.items():
            build(k, cfg["root"], cfg["keep"], cfg["note"])
        return 0
    cfg = GAMES[which]
    build(which, cfg["root"], cfg["keep"], cfg["note"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
