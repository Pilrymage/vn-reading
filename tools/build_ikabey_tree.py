#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""066 Ikabey: one 170k-char slab -> prologue + three chapters, scene by scene.

Why the shipped record is flat
------------------------------
`extract_light.py` emitted the EXEC message table in order and dropped the
label table, so all 6,144 story lines land under a single `part` and the reader
gets no chapter and no scene at all.

Scene evidence (in-container, recomputable)
-------------------------------------------
Same method the 057 Dies irae report used (`build_dies_source.py`), re-applied
to this build:

* seg4 (`code`) decodes with the published FreeMalie width table; this build
  needs `LOADSTRING3` width 0 and `CALL_CB` width 2 — with those, the stream
  ends exactly at EOF and **all 172 labels land on an instruction start**
  (`build_ikabey_probe.py` prints that self-check);
* every printed line is `CALL <_ms_message>`; the call count is 4,776, exactly
  the message-table length, so message order *is* `_ms_message` call order;
* each call is attributed to the label whose address range contains it, and the
  51 owning labels get contiguous, disjoint, gapless ranges (asserted below).

The label names are the story ids: `r_0_a` (prologue), `r_1_a … r_1_m`,
`r_2_a … r_2_q`, `r_3_a … r_3_n` — i.e. four blocks, `r_0` + three chapters.
The game ships no chapter title card (the whole message table has no `第…章`
line), so the block names are 序章 / 第一章 / 第二章 / 第三章 and each scene is
labelled by its own id plus its opening line.

Flatness is a real property of this title, not a missing branch: the published
walkthrough states the game has no choices at all ("選択肢がなく1本道です").
The 14 `choice` records in the shipped record are the engine's own UI strings
(`■シナリオ開始`, character names, `シナリオ処理が開始しました。`) harvested
from seg3; they stay in the book, in an appendix that says so.

Text is not re-extracted from a different path: the per-message line splitting
below is the *same* code path as `extract_light.records_from_exec` (imported
helpers, same order), and the concatenation is asserted to equal the shipped
record's 6,144 story records one by one.  Char delta must be 0.

Output: data/nitro_records/066-Ikabey-tree.json   (original untouched)
Usage:  python build_ikabey_tree.py [--dry]
"""
from __future__ import annotations

import bisect
import io
import json
import re
import struct
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import engine_light_malie as M  # noqa: E402
from build_dies_probe import Tables  # noqa: E402
from build_ikabey_probe import EXEC, OPS, decode  # noqa: E402
from emit import TEXT_KINDS, stats, write_book  # noqa: E402
from extract_light import SPEAKERS_IKABEY, WORD, clean_line, line_kind  # noqa: E402

RECORDS = HERE.parent / "data" / "nitro_records"
ROOT = "066-Ikabey"
NEW_ROOT = f"{ROOT}-tree"
OLD_CHARS = 169830
OLD_RECORDS = 6158
OLD_STORY = 6144          # 6,158 text records minus the 14 UI strings
CHAPTERS = {"0": "序章", "1": "第一章", "2": "第二章", "3": "第三章"}
CUES = {
    "r_0_a": "酒吧里的采访开始",
    "r_1_a": "海德里希卿与黄金",
    "r_2_a": "迪娜问起「癌」",
    "r_3_a": "克劳迪娅从梦中醒来",
}


def func_index(functions, name: str) -> int:
    for i, (nm, _a) in enumerate(functions):
        if nm == name:
            return i
    raise KeyError(name)


def message_lines(img, speakers: dict[str, str]) -> list[list[dict]]:
    """Same rules as extract_light.records_from_exec, kept per message."""
    out: list[list[dict]] = []
    for i in range(img.message_count()):
        toks = M.parse_message(img.message_raw(i))
        voice, body = M.message_text(toks)
        pfx = (re.match(r"(v_[a-z]+)", voice).group(1)
               if voice and re.match(r"(v_[a-z]+)", voice) else voice)
        speaker = speakers.get(pfx, "")
        if voice and not speaker:
            speaker = pfx[2:] if pfx.startswith("v_") else pfx
        recs: list[dict] = []
        for hard in body.split("\n"):
            line = clean_line(hard)
            if not line:
                continue
            if not WORD.search(line) and not (len(line) > 1 and line[0] in "「『"):
                continue
            kind = line_kind(line, speaker if voice else "")
            recs.append({"kind": kind,
                         "speaker": speaker if kind == "speech" else "",
                         "text": line})
        out.append(recs)
    return out


def scene_ownership(img, t: Tables) -> tuple[list[tuple[str, list[int]]], dict]:
    """-> [(label, message indices)] in code order + the self-check numbers."""
    F_MSG = func_index(t.functions, "_ms_message")
    _F_LAB = func_index(t.functions, "MALIE_LABLE")
    labs = sorted(((o, n) for n, o in t.labels if not n.startswith("$L")))
    lab_off = [o for o, _n in labs]
    lab_name = [n for _o, n in labs]

    def owner(pos: int) -> str:
        k = bisect.bisect_right(lab_off, pos) - 1
        return lab_name[k] if k >= 0 else "?"

    pool = M.split_seg3(t.seg3)
    calls: list[int] = []
    pending = ""
    for pos, op, _name, val in decode(t.code):
        if op in (0x2D, 0x03):
            idx = val[0] if isinstance(val, tuple) else val
            if idx == F_MSG:
                calls.append(pos)
        elif op == 0x04 and val == F_MSG:
            calls.append(pos)
        elif op in (0x09, 0x0A, 0x0C) and val < len(pool):
            pending = pool[val]
    assert len(calls) == img.message_count(), (len(calls), img.message_count())
    per: dict[str, list[int]] = defaultdict(list)
    for i, p in enumerate(calls):
        per[owner(p)].append(i)
    assert all(v == list(range(v[0], v[-1] + 1)) for v in per.values()), \
        "message ranges per label are not contiguous"
    order = sorted(per.items(), key=lambda kv: kv[1][0])
    # a gap would mean a message belongs to no decoded label
    flat = [i for _nm, idx in order for i in idx]
    assert flat == sorted(flat) and flat == list(range(len(flat))), "ownership has holes"
    info = {
        "instr": sum(1 for _ in decode(t.code)),
        "label_addresses": len(t.labels),
        "scene_labels_with_messages": len(order),
        "ms_message_calls": len(calls),
        "messages": img.message_count(),

    }
    return order, info


def build() -> tuple[list[dict], dict, list[dict]]:
    raw, layer = M.load_exec(str(EXEC))
    t = Tables(raw)
    img = M.ExecImage(raw)
    assert img.ok(), "EXEC parse does not end at EOF"
    per_msg = message_lines(img, SPEAKERS_IKABEY)
    order, info = scene_ownership(img, t)

    records: list[dict] = []
    report: list[dict] = []
    chapter = None
    scene_no = 0
    for label, idx in order:
        chap = label.split("_")[1] if len(label.split("_")) > 2 else "0"
        title = CHAPTERS.get(chap, f"第{chap}块")
        if title != chapter:
            chapter = title
            scene_no = 0
            records.append({"kind": "part", "speaker": "", "text": title})
        scene_no += 1
        body = [r for i in idx for r in per_msg[i]]
        cue = CUES.get(label)
        if not cue and body:
            cue = body[0]["text"].strip().strip("「」")[:22]
        records.append({"kind": "section", "speaker": "",
                        "text": f"▸ 第{scene_no}场（{label}）　{cue or ''}".rstrip()})
        records.extend(body)
        records.append({"kind": "pagebreak", "speaker": "", "text": ""})
        report.append({"chapter": title, "scene": label, "scene_no": scene_no,
                       "messages": f"{idx[0]}–{idx[-1]}", "records": len(body),
                       "chars": sum(len(r["text"]) for r in body)})
    info["layer"] = layer
    return records, info, report


def appendix(old_tail: list[dict]) -> list[dict]:
    out = [{"kind": "part", "speaker": "",
            "text": "附录 · 系统界面字符串（非剧情，游戏本身无选项）"}]
    out.append({"kind": "section", "speaker": "", "text": "▸ seg3 字符串池里的 UI 文案"})
    out.extend(old_tail)
    out.append({"kind": "pagebreak", "speaker": "", "text": ""})
    return out


def verify(old: list[dict], new: list[dict]) -> dict:
    old_txt = [(r["kind"], r.get("speaker", ""), r["text"])
               for r in old if r["kind"] in TEXT_KINDS]
    new_txt = [(r["kind"], r.get("speaker", ""), r["text"])
               for r in new if r["kind"] in TEXT_KINDS]
    old_chars = sum(len(t[2]) for t in old_txt)
    new_chars = sum(len(t[2]) for t in new_txt)
    assert old_chars == new_chars == OLD_CHARS, (old_chars, new_chars)
    assert len(old_txt) == len(new_txt) == OLD_RECORDS, (len(old_txt), len(new_txt))
    assert old_txt == new_txt, "text sequence differs"
    return {
        "old_records": len(old_txt), "new_records": len(new_txt),
        "old_chars": old_chars, "new_chars": new_chars,
        "chars_delta": new_chars - old_chars,
        "sequence_identical": old_txt == new_txt,
        "old_parts": sum(1 for r in old if r["kind"] == "part"),
        "new_parts": sum(1 for r in new if r["kind"] == "part"),
        "new_sections": sum(1 for r in new if r["kind"] == "section"),
        "new_pagebreaks": sum(1 for r in new if r["kind"] == "pagebreak"),
        "heading_chars": sum(len(r["text"]) for r in new
                             if r["kind"] in ("part", "section")),
        "old_heading_chars": sum(len(r["text"]) for r in old
                                 if r["kind"] in ("part", "section")),
        "new_stats": stats(new),
    }


def main(argv: list[str]) -> int:
    old = json.loads((RECORDS / f"{ROOT}.json").read_text(encoding="utf-8"))["records"]
    old_story = [r for r in old if r["kind"] in TEXT_KINDS][:OLD_STORY]
    old_tail = [r for r in old if r["kind"] in TEXT_KINDS][OLD_STORY:]
    assert len(old_tail) == 14 and all(r["kind"] == "choice" for r in old_tail)

    records, info, report = build()
    story = [r for r in records if r["kind"] in TEXT_KINDS]
    # the replayed message lines must equal the shipped story lines, 1:1
    got = [(r["kind"], r.get("speaker", ""), r["text"]) for r in story]
    want = [(r["kind"], r.get("speaker", ""), r["text"]) for r in old_story]
    assert got == want, f"replayed story lines differ at {next(i for i, (a, b) in enumerate(zip(got, want)) if a != b)}"
    records = records + appendix(old_tail)

    print("exec self-check:", json.dumps(info, ensure_ascii=False))
    for row in report:
        print(f"  {row['chapter']:<6} {row['scene']:<8} {row['messages']:>11} "
              f"{row['records']:>5}段 {row['chars']:>6}字")
    checks = verify(old, records)
    print("checks:", json.dumps({k: v for k, v in checks.items() if k != "new_stats"},
                                ensure_ascii=False, indent=1))
    if "--dry" in argv:
        return 0

    note = (
        "结构重排（tree 版，原记录 066-Ikabey.json 未改动）："
        "data/system/exec.dat（Malie 明文 EXEC，version 2）用公开 FreeMalie 宽度表解码 code，"
        "本作需把 LOADSTRING3 宽度改为 0、CALL_CB 改为 2——如此字节流正好解到 EOF，"
        "且 172 个 label 地址全部落在指令起点（自检见 build_ikabey_probe.py）。"
        "每一行正文都是一次 CALL _ms_message，调用数 4776 与消息表长度完全相等，"
        "故按『调用位置落在哪个 label 的地址区间』归属消息：51 个场景 label 各自拿到连续、"
        "无缺口、互不重叠的消息区间（脚本里 assert）。"
        "label 自带场景号：r_0_a 为序章，r_1_a…r_1_m、r_2_a…r_2_q、r_3_a…r_3_n 为第一～三章，"
        "因此章界来自 label 表而非推测；游戏正文没有章节字幕，场名按 label 号 + 首句标注。"
        "本作无分支：攻略明确写着『選択肢がなく1本道』，脚本里也没有选项；"
        "原记录末尾 14 条 choice 实为 seg3 字符串池里的引擎 UI 文案（■シナリオ開始 等），"
        "仍全量保留，但移到『附录 · 系统界面字符串』并注明非剧情。"
        "正文逐条沿用原记录（同一套 clean/说话人映射），顺序完全一致："
        "段数 6158、字数 169830，字数差 0。"
    )
    out = write_book(root=NEW_ROOT, records=records,
                     file=r"Dies Irae～Interview with Kaziklu Bey～\data\system\exec.dat",
                     codec="utf-16le", engine="malie (light, plaintext EXEC v2)",
                     tag="熟肉", note=note)
    print("wrote:", out)
    return 0


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    raise SystemExit(main(sys.argv))
