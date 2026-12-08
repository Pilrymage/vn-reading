#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""076-Pygmalion of Overlapping Shadows  (propeller / ShiinaRio-style MPK)

Pipeline
    Scenario.mpk  --engine_mpk_star-->  Scenario\\*.msc
    *.msc         --this file------->   records  --emit.write_book-->  data/nitro_records

.msc is compiled bytecode.  Every string is stored as
        u32 length | raw shift-jis bytes
and a *message* (what the reader sees) is introduced by the opcode tail
        05 00 00 | u32 message-id | u32 length | text
so a string counts as prose only when those three bytes precede it.  Everything
else is a resource name (`bg\\BG230c.mgr`, `v\\YAN52500.ogv`), a label
(`Episode.Yang`) or a config token, and is dropped.

In-text control codes: `_r` is a hard line break.  Speech lines are
        【speaker】「line」
narration has no bracket at all.
"""
from __future__ import annotations

import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from emit import write_book                      # noqa: E402
import engine_mpk_star as mpk                    # noqa: E402

ROOT = "076-Pygmalion of Overlapping Shadows"
BASE = Path(r"F:\Galgame\_extract") / ROOT
GAME = BASE / "愿望的碎片与白银契约者"
WORK = BASE / "_mpk"

MSG_MARK = b"\x05\x00\x00"
SPEAKER = re.compile(r"^【([^】]{1,24})】\s*")
QUOTED = re.compile(r"^「(.*)」$", re.S)
JP = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")
RESOURCE = re.compile(r"\.(mgr|ogv|msc|wav|ogg|mpg|bmp|png|jpg|dat|bin|txt|ini)$", re.I)
TAG = re.compile(r"\[,[^\]]*\]")            # [,*5,,]  layout tag
RUBY = re.compile(r"<([^,<>]+),([^<>]+)>")   # <楊麗鳳,ヤン・レイファン>  ruby

# chapter order: main story first, UI/support archives last
ORDER = ["01game", "01gamenov1", "01gamenov2", "01gamenov3", "01gameci", "01gamemv",
         "01gament", "01extragame", "01extragamenov2", "06dialog", "06extradialog",
         "04log", "99opening"]

TITLES = {
    "agreement": "本編", "jessica": "ジェシカ編", "mina": "光奈編", "mina-sub": "光奈編・補",
    "minawa-toko": "光奈・永遠編", "raira": "ライラ編", "riko": "璃子編", "yan": "ヤン編",
}


def decode_strings(raw: bytes):
    """Yield (offset, text) for every well-formed length-prefixed sjis string."""
    n = len(raw)
    i = 0
    while i + 4 <= n:
        ln = struct.unpack_from("<I", raw, i)[0]
        if 2 <= ln <= 2000 and i + 4 + ln <= n:
            blob = raw[i + 4:i + 4 + ln]
            try:
                s = blob.decode("shift_jis")
            except UnicodeDecodeError:
                s = None
            if s is not None and s.isprintable():
                yield i, s
                i += 4 + ln
                continue
        i += 1


def clean(text: str) -> str:
    text = text.replace("_r", "\n").replace("_n", "\n").replace("\r", "")
    text = TAG.sub("", text)
    text = RUBY.sub(r"\1", text)
    text = text.replace("\u3000", " ")
    return "\n".join(ln.strip() for ln in text.split("\n")).strip()


def chapter_key(stem: str) -> str:
    m = re.match(r"([a-z\-]+)", stem)
    return m.group(1) if m else stem


def sort_key(stem: str):
    for i, o in enumerate(ORDER):
        if stem == o or stem.startswith(o):
            return (0, i, stem)
    return (1, 0, stem)


def main() -> None:
    # ---------- 1. unpack Scenario.mpk ----------
    WORK.mkdir(parents=True, exist_ok=True)
    src = GAME / "Scenario.mpk"
    if not any(WORK.rglob("*.msc")):
        mpk.extract(src, WORK)
    scripts = sorted(WORK.rglob("*.msc"), key=lambda p: sort_key(p.stem))
    print(f"{len(scripts)} scripts")

    records: list[dict] = []
    kept_files = 0
    for p in scripts:
        raw = p.read_bytes()
        lines: list[tuple[str, str]] = []
        for off, s in decode_strings(raw):
            if off < 7 or raw[off - 7:off - 4] != MSG_MARK:
                continue
            if RESOURCE.search(s) or "\\" in s:
                continue
            if not JP.search(s):
                continue
            t = clean(s)
            if len(t) < 2:
                continue
            spk = ""
            # the engine can stack a placeholder name on top of the real one:
            #   【？？？】/【光奈A】「...」   -> take the innermost name
            for _ in range(2):
                t = t.lstrip("/ ").strip()
                m = SPEAKER.match(t)
                if not m:
                    break
                spk = m.group(1).strip()
                t = t[m.end():]
            q = QUOTED.match(t)
            if q:
                t = q.group(1)
            t = clean(t)
            if t:
                lines.append((spk, t))
        if len(lines) < 5:
            continue
        kept_files += 1
        ck = chapter_key(p.stem)
        label = TITLES.get(ck, ck)
        records.append({"kind": "part", "speaker": "",
                        "text": f"{label} — {p.stem}"})
        for spk, t in lines:
            records.append({"kind": "speech" if spk else "narration",
                            "speaker": spk, "text": t})

    body = [r for r in records if r["kind"] in ("speech", "narration")]
    chars = sum(len(r["text"]) for r in body)
    print(f"kept {kept_files} scripts -> {len(body)} lines / {chars} chars")
    if body:
        for r in body[:5]:
            print("   ", r["kind"], r["speaker"], r["text"][:40])

    write_book(
        root=ROOT,
        records=records,
        file="Scenario.mpk",
        codec="shift_jis",
        engine="propeller / ShiinaRio-MPK",
        title="願いの欠片と白銀の契約者",
        note=("Scenario.mpk 内 115 个 .msc 脚本；字符串为 u32 长度前缀 + Shift-JIS，"
              "对白由 05 00 00 操作码标记。语料为日文原版：汉化补丁只发布了一个 "
              "Agreement_chs.exe，其 10.3MB overlay 熵 8.000 为加密载荷，未含明文中文。"),
    )


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
