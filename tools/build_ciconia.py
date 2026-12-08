#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Build 033-Ciconia as a chapter book from `pscript.dat`.

Why re-parse
------------
The shipped record is a flat list: the extractor decoded `pscript.dat`, emitted
every `langjp` page in file order, and threw away the label table.  The script
itself is a clean NScripter label table (prologue / act1..act25 / act25b /
fragments / tips), so the chapter structure is not a guess: it is the label the
page sits under.

This module re-parses with the *same* page state machine as
`extract_ciconia.py` and keeps a line number per record, then asserts the
re-parsed body is identical to the shipped record (kind, speaker, text, order)
before any heading is inserted.  That assertion is what makes the reordering
safe: if one page moved, the build refuses to write.

Structure (evidence in `data/剧情结构_Ciconia.md`)
--------------------------------------------------
* `*prologue`         the arm-knight promo film (73 pages)
* `*act1` .. `*act25` 25 acts; the chapter-select table at line 44486 lists one
  Chinese title per act, in order
* `*act25b`           closing part of act 25
* `movie_f01_*`       fragment 01 text
* `tips001..016`      TIPS glossary (1,620 pages, 14 % of the text)
* two stray pages from the chapter-select menu at the head of the file

There are no story `choice` records: every in-game menu is drawn with sprite
buttons (`spbtn`) whose labels are images, so the script carries no option text
to quote.  The chapter-select `select` statements are UI, not story.

Run:  python build_ciconia.py            # probe: unit census, no write
      python build_ciconia.py --write    # write 033-Ciconia-tree.json
"""
from __future__ import annotations

import json
import re
import sys
from collections import OrderedDict, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from emit import RECORDS, TEXT_KINDS, write_book  # noqa: E402

SRC = Path(r"F:\Galgame\_extract\033-Ciconia\Ciconia When They Cry Phase 1\pscript.dat")
XOR = 0x84
LANG_ZH = "langjp"
LANG_EN = "langen"

SPEAKER = re.compile(r"^【([^】]{1,20})】\s*$")
CTRL = re.compile(r"！[a-z]\d*|！w\d+|\^")
COLOUR = re.compile(r"#[0-9A-Fa-f]{6}")
SYS_LINE = {"！sd"}
QUOTES_OPEN = "\u300c\uff62"
QUOTES_CLOSE = "\u300d\uff63"
LABEL = re.compile(r"^\*([A-Za-z0-9_]+)")

# Chapter-select table, `*scenario_jump_name`, lines 44498-44522 (Japanese slot
# of the patch — the Chinese list).  Act 23 is suspect: the patch repeats
# 預言之刻, while the English list in the same table says "Revolt of the Drones".
ACT_TITLES = [
    "國際平和軍旗祭", "代表選手入場", "辛苦了大浴場", "平行處理者", "菲亞・德拉希",
    "人格混和的人権侵犯", "三位國王", "第三項資質", "Monster Party", "世界同時多處紛爭",
    "平和守護者", "禮物", "身為程式的證據", "和平的價值與相應的重量", "騎士團結成",
    "辛苦了大情慾？", "不能死，不能殺。", "神的劇本", "世界同時停戰與恐怖份子",
    "災害烏托邦", "回歸塵土的尊嚴", "第２次世界同時停戰", "預言之刻※",
    "天災是兒童套餐", "預言之刻",
]


def decode(path: Path) -> str:
    return bytes(b ^ XOR for b in path.read_bytes()).decode("utf-8", "replace")


def clean(body: str) -> str:
    body = CTRL.sub("", body)
    body = COLOUR.sub("", body)
    body = body.replace("\\", "").replace("@", "").replace("＠", "")
    body = re.sub(r"/+$", "", body.rstrip())
    body = body.replace("\u3000", " ")
    body = re.sub(r"[ \t]{2,}", " ", body)
    return body.strip()


def tidy(text: str) -> str:
    text = text.strip()
    for _ in range(4):
        before = text
        text = text.strip()
        if text[:1] in tuple(QUOTES_OPEN):
            text = text[1:]
        if text[-1:] in tuple(QUOTES_CLOSE):
            text = text[:-1]
        text = text.strip()
        if text == before:
            break
    return text


def parse_lines(text: str) -> list[dict]:
    """Same state machine as extract_ciconia.parse, plus `line` per record."""
    out: list[dict] = []
    speaker = ""
    pending: list[str] = []
    page_speaker = ""
    start_line = 0

    def open_page(body: str) -> None:
        """Same rule as extract_ciconia: the first glyph decides the speaker."""
        nonlocal page_speaker
        lead = body[:1]
        if lead == "「":
            page_speaker = speaker
        elif lead in ("\u3000", " ", "\t"):
            page_speaker = ""
        else:
            page_speaker = speaker

    def flush(lineno: int) -> None:
        nonlocal pending, page_speaker
        if not pending:
            return
        body = tidy(clean("".join(pending)))
        whose = page_speaker
        pending = []
        page_speaker = ""
        if not body:
            return
        m = SPEAKER.match(body)
        if m:
            whose = m.group(1).strip() or whose
            body = tidy(body[m.end():])
            if not body:
                return
        out.append(
            {
                "kind": "speech" if whose else "narration",
                "speaker": whose,
                "text": body,
                "line": start_line,
            }
        )

    lines = text.split("\n")
    for i, raw in enumerate(lines):
        s = raw.strip()
        if not s:
            if pending and not pending[0].lstrip().startswith("「"):
                flush(i)
            continue
        if s.startswith(LANG_EN):
            continue
        if s.startswith(LANG_ZH):
            body = s[len(LANG_ZH):]
            m = SPEAKER.match(body.strip())
            if m:
                flush(i)
                speaker = m.group(1).strip()
                continue
            body = body.strip()
            if not body or body in SYS_LINE:
                continue
            if not pending:
                start_line = i
                open_page(body)
            pending.append(body)
            if body.rstrip("\\").rstrip().endswith("」"):
                flush(i)
            continue
        flush(i)
    flush(len(lines) - 1)
    return out


def unit_of(label: str) -> str:
    """Map a script label to one book unit."""
    if label.startswith("movie_prologue") or label == "prologue":
        return "prologue"
    m = re.match(r"movie_act(\d+)", label)
    if m:
        return f"act{int(m.group(1))}"
    m = re.match(r"(act\d+)(b?)$", label)
    if m:
        return m.group(1) + m.group(2)
    if label.startswith("phase1"):
        return "act1"
    if label.startswith("movie_f01"):
        return "fragment"
    if label.startswith("tips"):
        return "tips"
    if label.startswith(("flagment", "fragment")):
        return "fragment"
    return "menu"


UNIT_ORDER = (
    ["prologue"]
    + [f"act{i}" for i in range(1, 26)]
    + ["act25b", "fragment", "tips", "menu"]
)


def head_of(unit: str) -> str:
    if unit == "prologue":
        return "序章　空降机兵"
    if unit == "act25b":
        return "終幕（第25幕之后）"
    if unit == "fragment":
        return "断章　Fragment 01"
    if unit == "tips":
        return "附录　TIPS（用语集）"
    if unit == "menu":
        return "附录　菜单与引擎残留"
    n = int(unit[3:])
    return f"第{n}幕　{ACT_TITLES[n - 1]}"


def build(recs: list[dict], rec_units: list[str]) -> int:
    units: dict[str, list[dict]] = OrderedDict((u, []) for u in UNIT_ORDER)
    for r, u in zip(recs, rec_units):
        r.pop("line", None)
        units[u].append(r)

    body_chars = sum(len(r["text"]) for r in recs)
    out: list[dict] = []
    chapters = []
    for u in UNIT_ORDER:
        rs = units[u]
        if not rs:
            continue
        out.append({"kind": "part", "speaker": "", "text": head_of(u)})
        out.extend(rs)
        chapters.append(
            {"unit": u, "title": head_of(u), "records": len(rs),
             "chars": sum(len(r["text"]) for r in rs)}
        )
        print(f"{head_of(u):<26} {len(rs):>5} 段 {chapters[-1]['chars']:>7} 字")

    print(f"\n合计 {sum(c['records'] for c in chapters)} 段 / "
          f"{sum(c['chars'] for c in chapters)} 字（原书 {body_chars}）")
    assert sum(c["chars"] for c in chapters) == body_chars
    assert sum(c["records"] for c in chapters) == len(recs)

    write_book(
        root="033-Ciconia-tree",
        records=out,
        file="pscript.dat",
        codec="utf-8 (xor 0x84)",
        engine="PONScripter (07th Expansion)",
        title="Ciconia When They Cry Phase 1（分幕本）",
        note=(
            "按 pscript.dat 的 *prologue / *act1..*act25 / *act25b / *movie_f01 / "
            "*tips001-016 标签重排为 28 部；正文页序与原记录逐条相同，未增删一字。"
            "幕名取自 *scenario_jump_name 的章节选择表（第23幕补丁误作「預言之刻」，"
            "英文表为 Revolt of the Drones）。剧内选项为 spbtn 图片按钮，脚本无选项文字，"
            "故不出 choice 记录。"
        ),
    )
    payload = json.loads((RECORDS / "033-Ciconia-tree.json").read_text(encoding="utf-8"))
    payload["chapters"] = chapters
    payload["source_records"] = len(recs)
    payload["source_chars"] = body_chars
    (RECORDS / "033-Ciconia-tree.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return 0


def main() -> int:
    write = "--write" in sys.argv
    text = decode(SRC)
    recs = parse_lines(text)
    print(f"parsed {len(recs)} records, {sum(len(r['text']) for r in recs)} chars")

    orig = json.loads((RECORDS / "033-Ciconia.json").read_text(encoding="utf-8"))
    old = orig["records"]
    same = len(old) == len(recs) and all(
        a["kind"] == b["kind"] and a["speaker"] == b["speaker"] and a["text"] == b["text"]
        for a, b in zip(old, recs)
    )
    print(f"identical to shipped record: {same}")
    if not same:
        for i, (a, b) in enumerate(zip(old, recs)):
            if a["text"] != b["text"] or a["speaker"] != b["speaker"]:
                print(f"  first diff at {i}: {a} != {b}")
                break
        return 1

    label_at: list[str] = []
    cur = ""
    for raw in text.split("\n"):
        m = LABEL.match(raw.strip())
        if m:
            cur = m.group(1)
        label_at.append(cur)
    rec_units = [unit_of(label_at[r["line"]]) for r in recs]

    census: dict[str, list[int]] = OrderedDict()
    for r, u in zip(recs, rec_units):
        census.setdefault(u, [0, 0])
        census[u][0] += 1
        census[u][1] += len(r["text"])
    unknown = [u for u in census if u not in UNIT_ORDER]
    print("units:", len(census), "unknown:", unknown)
    for u in UNIT_ORDER:
        if u in census:
            print(f"  {u:<10} recs={census[u][0]:>5} chars={census[u][1]:>7}  {head_of(u)}")
    for u in unknown:
        print(f"  !! {u} recs={census[u][0]} chars={census[u][1]}")

    # heads/tails, to sanity-check act titles
    print("\n-- act heads / tails --")
    for u in UNIT_ORDER:
        rs = [r for r, uu in zip(recs, rec_units) if uu == u]
        if not rs:
            continue
        title = head_of(u)
        print(f"{title:<26} head={rs[0]['text'][:34]!r:<38} "
              f"tail={rs[-1]['text'][:24]!r}")

    if not write:
        print("\n(probe only; pass --write to emit the chapter book)")
        return 0
    return build(recs, rec_units)


if __name__ == "__main__":
    raise SystemExit(main())
