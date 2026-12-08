#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""SiglusEngine `Scene.*` -> `emit.write_book()` records.

Pipeline: pack header -> per-scene LZSS blob (two XOR layers) -> `S_tnm_scn_header`
-> UTF-16LE string pool (index-XOR codec) -> bytecode walk for TEXT/NAME events.

Usage:
    python extract_siglus.py chs          # 087 Angel Beats, Scene.chs
    python extract_siglus.py zh           # 091 Summer Pockets, SceneZH.pck
"""
from __future__ import annotations

import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_siglus as S  # noqa: E402
import engine_siglus_code as C  # noqa: E402
from emit import write_book  # noqa: E402

# Solved per title by `engine_siglus.solve_element` (see data/engine_trials/siglus.json).
# `cc cf 57 c8` is the exact prefix (`arc_size == index size`); the rest comes from
# whole-chunk residue voting + single-byte hill climbing, verified by all 363
# scenes decoding to a valid `S_tnm_scn_header`.
ELEMENTS = {
    "Scene.chs": bytes.fromhex("DDE02EF6DE30EF64078B19A84ED3BB14"),
    "SceneZH.pck": bytes.fromhex("CCCF57C86B921490932DB71688571530"),
}

TARGETS = {
    "chs": {
        "path": r"D:\siglus_work\Scene.chs",
        "root": "087-Angel Beats! First Beat",
        "file": "Angel Beats! -1st beat- v1.03/Scene.chs",
        "note": "",
    },
    "zh": {
        "path": r"D:\siglus_work\SceneZH.pck",
        "root": "091-Summer Pockets",
        "file": "Summer Pockets/SceneZH.pck",
        "note": "",
    },
}

CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
JPK = re.compile(r"[\u3040-\u30ff]")
CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
NAME_TAG = re.compile(r"^【([^】]{1,24})】\s*")
SPEECH_HEAD = ("「", "『", "（", "“", "『")
# Siglus keeps the "unknown name" placeholder as the live name flag, so it leaks
# onto every following line.  Treat it as "no speaker" instead of a real name.
PLACEHOLDER_SPEAKERS = {"？", "？？", "???", "？？？", "—", "―", "-", "？？？?"}


def labels_of(d: bytes, h: S.SceneHeader) -> list[int]:
    out: list[int] = []
    for ofs, cnt in ((h.label_list_ofs, h.label_cnt),
                     (h.z_label_list_ofs, h.z_label_cnt)):
        if cnt and ofs and ofs + cnt * 4 <= len(d):
            out.extend(struct.unpack_from(f"<{cnt}i", d, ofs))
    return out


def string_indices_of(d: bytes, h: S.SceneHeader) -> list[int]:
    """`namae_list`: string indices of every registered name flag."""
    if not h.namae_cnt or not h.namae_list_ofs:
        return []
    return list(struct.unpack_from(f"<{h.namae_cnt}i", d, h.namae_list_ofs))


def clean(s: str) -> str:
    s = s.replace("\u3000", " ").replace("\r", "\n")
    s = CTRL.sub("", s)
    return s.strip()


MAX_INHERIT_RUN = 3


def scene_records(pk: S.Pack, idx: int, strings: list[str], events: list[C.Event],
                  labels: list[int] | None = None) -> list[dict]:
    """Turn TEXT events into records.

    `\\name` in Siglus persists until it is changed, and the compiler only emits a
    `0x32 NAME` when the speaker *changes* — so an unpaired line inherits the last
    name.  Inheritance is bounded to `MAX_INHERIT_RUN` consecutive lines and is
    reset by a narration line, because a missed name change otherwise runs away
    (one stale name was claiming 7,220 lines).  Blank is preferable to wrong.
    """
    recs: list[dict] = []
    speaker = ""            # last name that was actually attached to a message
    run = 0                 # consecutive inherited lines under that name
    for ev in events:
        if ev.kind == "name":
            continue
        if not (0 <= ev.value < len(strings)):
            continue
        raw = clean(strings[ev.value])
        if not raw:
            continue
        m = NAME_TAG.match(raw)
        inline_name = ""
        if m:
            inline_name = m.group(1)
            raw = raw[m.end():].strip()
            if not raw:
                continue
        spk = inline_name
        paired = ""
        if ev.speaker is not None and 0 <= ev.speaker < len(strings):
            paired = clean(strings[ev.speaker])
            if paired in PLACEHOLDER_SPEAKERS:
                paired = ""
            if paired:
                speaker = paired            # a fresh `\name`: the run restarts
                run = 0
        if spk:
            kind = "speech"
        elif raw.startswith(("（", "(")):
            kind, spk = "narration", ""
            speaker, run = "", 0            # narration closes the dialogue run
        elif raw.startswith(SPEECH_HEAD):
            kind = "speech"
            if paired:
                spk = paired
            elif run < MAX_INHERIT_RUN:
                spk, run = speaker, run + 1
            else:
                spk = ""                    # run too long: stop guessing
        elif paired:
            kind, spk = "speech", paired
        elif raw.startswith(("▷", "・選択", "選択肢")):
            kind, spk = "choice", ""
        else:
            kind, spk = "narration", ""
            speaker, run = "", 0
        if spk.strip() in PLACEHOLDER_SPEAKERS:
            spk = ""
        recs.append({"kind": kind, "speaker": spk if kind == "speech" else "", "text": raw})
    return recs


def main() -> None:
    which = sys.argv[1] if len(sys.argv) > 1 else "chs"
    cfg = TARGETS[which]
    pk = S.open_pack(cfg["path"])
    name = pk.path.name
    if name in ELEMENTS:
        pk.element = ELEMENTS[name]
    else:
        pk.element = S.solve_element(pk)

    records: list[dict] = []
    seen_part = None
    seen_scene = None
    n_scene = 0
    used = 0
    for i in range(pk.header.scn_data_cnt):
        if not pk.blob(i):
            continue
        try:
            d = pk.scene_bytes(i)
        except S.SiglusError:
            continue
        if not S._header_ok(d):
            continue
        h = S.parse_scene_header(d)
        sname = pk.scene_names[i] if i < len(pk.scene_names) else f"scene{i:03d}"
        codec = S.detect_codec(d)
        strings = S.scene_strings(d, codec)
        code = d[h.scn_ofs:h.scn_ofs + h.scn_size]
        lab = labels_of(d, h)
        events = C.walk(code, entries=lab, labels=lab)
        recs = scene_records(pk, i, strings, events, lab)
        if not recs:
            continue
        used += 1
        parts = sname.split("_")
        part_title = f"{parts[0]} · {parts[1]}" if len(parts) > 1 else sname
        if part_title != seen_part:
            records.append({"kind": "part", "speaker": "", "text": part_title})
            seen_part = part_title
            seen_scene = None
        if sname != seen_scene:
            records.append({"kind": "section", "speaker": "", "text": sname})
            seen_scene = sname
        records.extend(recs)
        n_scene += 1

    texts = [r["text"] for r in records if r["kind"] in ("speech", "narration", "text", "choice")]
    chars = sum(len(t) for t in texts)
    cjk = sum(len(CJK.findall(t)) for t in texts)
    jpk = sum(len(JPK.findall(t)) for t in texts)
    print(f"{name}: scenes decoded={n_scene} (with text {used}) records={len(records)} "
          f"chars={chars} cjk={cjk} ({100 * cjk / max(1, chars):.1f}%) kana={jpk}")
    note = (f"{cfg['note']} " if cfg["note"] else "") + (
        f"SiglusEngine Scene 容器：LZSS + SCENE_KEY/16 字节 angou 双层 XOR；"
        f"逐场景 UTF-16LE 字符串池（index-XOR 28807）；b 字节码 TEXT/NAME 还原台词与说话人。"
        f"共 {n_scene} 个场景。")
    write_book(
        root=cfg["root"],
        records=records,
        file=cfg["file"],
        codec="utf-16le",
        engine="siglus",
        note=note,
    )


if __name__ == "__main__":
    main()
