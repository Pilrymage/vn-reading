#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""KiriKiriZ `.scn` -> book records, driven by the PSB tree (speakers included).

The earlier version of this file scanned the PSB string table for text runs.  That
got the words but lost two things, both fixed here:

* **order** — the string table is NUL-separated and sorted alphabetically, so the
  old book was alphabetical.  The compiled tree carries the real script order.
* **speakers** — each dialogue line is a tree node, and the name is a field of
  that node, not a separate string.

Two node schemas show up (keys are name-table indices and differ per title):

    9-nine  [speaker, title, text, extras, line_no, {commands}]
            e.g. ["蓮夜", "司令官", "「……ならば――キミたちは、敵だな」", [...], 72, {...}]
                 [null, null, "そのためならば、人殺しをも容認する……と。", null, 72, {...}]

    ATRI    [speaker, null, [[slot_speaker, slot_text], ...], null, line_no, {...}]
            narration is the short form  [null, [[...], ...]]
            the slots are 日本語 / English / 简体 / 繁體, so the language is chosen
            per line by classifying the slot text.

Detection is structural (a langtable is a list of `[str|None, str]` pairs; a 9-nine
line is a list whose [2] is a str and [4] is an int), never by key id.
"""
from __future__ import annotations

import os
import re
import struct
import sys
from pathlib import Path

TOOLS = Path(r"D:\github\vn-reading\tools")
sys.path.insert(0, str(TOOLS))

from emit import write_book  # noqa: E402
from engine_cxdec_psb import Psb  # noqa: E402
import extract_kkz_scn as E  # noqa: E402

CACHE = Path(os.environ.get("TEMP", ".")) / "kkz_cache"

_KANA = re.compile(r"[\u3040-\u30ff]")
_HAN = re.compile(r"[\u3400-\u9fff]")
_MARKUP = re.compile(r"%[a-z][^;%]{0,40};", re.I)
_TAG = re.compile(r"\[[^\[\]]{0,120}\]")
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_PARAM = re.compile(r"^[#\-0-9,.\s]+$")
_PUNCT_ONLY = re.compile(r"^[…―\-ー~〜!！?？.,、。;；:\s]+$")

SIMP = set("这个们来时候过说为个后发现实关开间题对应样让觉边还进义体别东华国学点么无电语头长门问闻风飞马鸟龙龟齿见观规亲爱气书车门东")
TRAD = set("這個們來時候過說為個後發現實關開間題對應樣讓覺邊還進義體別東華國學點麼無電語頭長門問聞風飛馬鳥龍龜齒見觀規親愛氣書車門東")


def log(msg: str) -> None:
    print(msg, flush=True)


def clean(text: str) -> str:
    text = _MARKUP.sub("", text)
    text = _TAG.sub("", text)
    text = _CTRL.sub("", text)
    text = text.replace("\\n", " ").replace("\u3000", " ")
    text = text.strip()
    for open_q, close_q in (("「", "」"), ("『", "』"), ('"', '"'), ("“", "”")):
        if text.startswith(open_q) and text.endswith(close_q) and len(text) > 2:
            text = text[1:-1].strip()
    return text


def cls(text: str) -> str:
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


def is_langtable(v) -> bool:
    if not isinstance(v, list) or not v:
        return False
    for e in v:
        if not (isinstance(e, list) and len(e) == 2):
            return False
        speaker, text = e
        if speaker is not None and not isinstance(speaker, str):
            return False
        if text is not None and not isinstance(text, str):
            return False
    return any(e[1] for e in v)


def pick_slot(pairs, weights: dict[str, int]) -> tuple[str, str]:
    """Choose the language slot by scoring the *text*, not the slot position.

    ATRI ships 日本語 / English / 简体 / 繁體 in one node, so the slot order alone
    cannot be trusted: a short kanji-only Japanese line scores the same as a
    Chinese one under a naive classifier.  `weights` encodes the preference.
    """
    best: tuple[int, str, str] | None = None
    for speaker, text in pairs:
        if not text:
            continue
        body = clean(text)
        if not body:
            continue
        kind = cls(body)
        if kind == "noise" and _PUNCT_ONLY.match(body):
            score = 1  # silent beat: worth printing, just not a language marker
        else:
            score = weights.get(kind, -1)
        if best is None or score > best[0]:
            best = (score, speaker or "", body)
    if best is None or best[0] <= 0:
        return "", ""
    return best[1], best[2]


# --------------------------------------------------------------------------
def open_psb(path: Path):
    data = path.read_bytes()
    nl = data.index(b"\n")
    adler = int(data[: nl].decode().split()[0], 16)
    got = E.recover(data[nl + 1 :], adler)
    if not got:
        return None
    plain, m1, m2, boundary = got
    psb = Psb.__new__(Psb)
    psb.d = plain
    try:
        psb.version, psb.encrypted = struct.unpack_from("<HH", plain, 4)
        f = struct.unpack_from("<8I", plain, 8)
        psb.string_offset, psb.string_data_start, psb.entrypoint = f[2], f[3], f[7]
        psb.names = [f"#{i}" for i in range(1024)]  # name table stays undecoded
        psb.strings = psb._read_strings()
    except Exception:
        return None
    psb.lenient = True
    psb.nodes = 0
    psb.budget = 2_000_000
    return psb


def records_of(psb, weights: dict[str, int], accept_jp: bool) -> list[dict]:
    out: list[dict] = []

    def emit(speaker: str, text: str) -> None:
        body = clean(text)
        if len(body) < 2 or len(body) > 400:
            return
        kana = len(_KANA.findall(body))
        han = len(_HAN.findall(body))
        if han + kana == 0:
            # silent beats ("……", "――", "！？") are real lines in a VN; only drop
            # things that are not made of punctuation at all
            if not _PUNCT_ONLY.match(body):
                return  # pure ASCII / parameter soup
        if _PARAM.match(body):
            return
        kind = cls(body)
        if kind == "jp" and not accept_jp:
            return
        who = (speaker or "").strip()
        if len(who) > 12:
            who = ""
        out.append(
            {
                "kind": "speech" if who else "narration",
                "speaker": who,
                "text": body,
            }
        )

    def walk(v, depth: int = 0) -> None:
        if depth > 80:
            return
        if isinstance(v, list):
            # ATRI: the node itself is (or carries) a language table
            if is_langtable(v):
                speaker, text = pick_slot(v, weights)
                if text:
                    emit(speaker, text)
                return
            for e in v:
                if isinstance(e, list) and is_langtable(e):
                    speaker, text = pick_slot(e, weights)
                    if text:
                        emit(speaker, text)
                        continue
                walk(e, depth + 1)
            return
        if isinstance(v, dict):
            for x in v.values():
                walk(x, depth + 1)
            return
        # 9-nine LINE: [speaker, title, text, extras, line_no, {commands}]
        # (handled by the caller via _nine_line because it needs the list itself)

    def walk_nine(v, depth: int = 0) -> None:
        if depth > 80:
            return
        if isinstance(v, list):
            line = _nine_line(v)
            if line is not None:
                speaker, text = line
                emit(speaker, text)
            for e in v:
                walk_nine(e, depth + 1)
            return
        if isinstance(v, dict):
            for x in v.values():
                walk_nine(x, depth + 1)

    root = psb.parse(psb.entrypoint)[0]
    walk_nine(root) if accept_jp else walk(root)
    return out


def _nine_line(v) -> tuple[str, str] | None:
    """[speaker, title, text, extras, line_no, {cmds}, ...] -> (speaker, text).

    Nodes come in 5..9 field variants: the long form repeats the same text twice
    at the end (markup-stripped copies), so only field 2 is ever used.
    """
    if len(v) < 5:
        return None
    if not isinstance(v[2], str) or not v[2]:
        return None
    if not isinstance(v[4], int):
        return None
    if v[0] is not None and not isinstance(v[0], str):
        return None
    if v[3] is not None and not isinstance(v[3], list):
        return None
    return (v[0] or ""), v[2]


# --------------------------------------------------------------------------
GAMES = {
    "atri": dict(
        root="094-Atri My Dear Moments",
        weights={'simp': 3, 'neutral': 2, 'trad': 1},
        accept_jp=False,
        note=(
            "PSB 树逐节点还原：对白节点按语言槽（日/英/简/繁）择简体，speaker 取槽内名字；"
            "XP3 内容层未加密，.scn 两段常量 XOR（边界=(adler&0x1EB)+0x1EF）"
        ),
    ),
    "nine": dict(
        root="069-9 Nine",
        weights={'jp': 3, 'neutral': 1},
        accept_jp=True,
        note=(
            "PSB 树逐节点还原：[说话人, 头衔, 文本, 附加, 行号] 结构，speaker 取节点首字段；"
            "汉化补丁 nine_haruiro_CHS.exe 为 Enigma 壳（.enigma1 41MB），中文取不到，故为日文原文"
        ),
    ),
}


def build(tag: str) -> None:
    cfg = GAMES[tag]
    files = sorted((CACHE / tag).glob("*.raw"))
    log(f"## {cfg['root']}: {len(files)} cached scripts")
    records: list[dict] = []
    seen: set[str] = set()
    bad = 0
    for i, p in enumerate(files):
        psb = open_psb(p)
        if psb is None:
            bad += 1
            continue
        try:
            recs = records_of(psb, cfg["weights"], cfg["accept_jp"])
        except Exception:
            bad += 1
            continue
        if len(recs) < 5:
            bad += 1
            continue
        if records:
            records.append({"kind": "pagebreak", "speaker": "", "text": ""})
        records.append({"kind": "section", "speaker": "", "text": p.name.split(".")[0]})
        last = None
        for r in recs:
            # only collapse immediate repeats: a repeated silent beat ("――") is
            # legitimate prose, a global de-dupe silently eats thousands of lines
            if r["text"] == last:
                continue
            last = r["text"]
            records.append(r)
        if (i + 1) % 10 == 0:
            log(f"   {i+1}/{len(files)} files, {len(records)} recs")
    chars = sum(len(r["text"]) for r in records)
    named = sum(1 for r in records if r.get("speaker"))
    speech = sum(1 for r in records if r["kind"] == "speech")
    log(f"   files_ok={len(files)-bad} bad={bad} records={len(records)} chars={chars}")
    log(f"   speech={speech} named={named} ({named/max(1,len(records)):.1%})")
    if len(records) < 20:
        log("   !! too few records, not writing")
        return
    write_book(
        root=cfg["root"],
        records=records,
        file="vol1.xp3" if tag == "atri" else "data.xp3",
        codec="utf-8" if tag == "atri" else "cp932",
        engine="kirikiri",
        note=cfg["note"],
    )


def main(argv: list[str]) -> int:
    which = argv[1] if len(argv) > 1 else "atri"
    if which == "both":
        for k in ("atri", "nine"):
            build(k)
        return 0
    build(which)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
