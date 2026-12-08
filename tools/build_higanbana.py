#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""052 / 52001 Higanbana (彼岸花の咲く夜に 第一夜・第二夜, NScripter) — 夜 → 話 tree.

The flat books are `engine_nscripter.read` output: every text line in *script
order*, all `kind="text"`, no heading of any kind.  Both books are short-story
collections of seven episodes, and the script proves it:

    *higan1_opning … *higan7_opning          one label per 話
    if %scenario_Number = 1 goto *higan1_standby   … = 7   the episode menu
    *higan1_standby / goto *higan1_opning            the table's targets

Reading the bytes in order is therefore wrong twice over:

  052    the archive stores 話 in the order 1 2 3 4 5 **7 6** — 第七話 before
         第六話, so the flat book reads the last two episodes swapped.
  52001  the order is 2 6 4 5 3 [*ry] 1 7 [extra] [*da] — five of the seven
         episodes are out of place, and two unlabelled fragments sit between
         them.

`*ry` and `*da` are never jumped to (grep finds only their definitions), and each
follows prose that ends with a line-continuation `\\`, so NScripter falls through
into them: `*ry` is the mirror-world tail of 第三話 and `*da` the punchline that
closes 番外編.  Both stay where the engine runs them.

The tail labels (`*eye1`, `*r_exit2_ep5`, `*introduction_flg`, `*jump_start`) are
`$tmp` / `j` / `Me_Play_Channel` lines that `parse_script` keeps as text.  They
are engine debris but they are *body text in the shipped record*, so they are not
deleted: they go to an appendix part, and the character count stays identical.

Body records are never regenerated.  The builder walks the script once to learn
which label each record belongs to, aligns that walk against the existing
`*-.json` record list record-by-record, and then moves whole label spans.  Any
drift in either side (a changed parser, a changed book) aborts the build.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import emit  # noqa: E402
import engine_nscripter as NS  # noqa: E402

DATA = TOOLS.parent / "data"
RECORDS = DATA / "nitro_records"
EXTRACT = Path(r"F:\Galgame\_extract")

HIGAN = "彼岸花の咲く夜に"

# The episode order is the script's own menu (`%scenario_Number` 1…7), not the
# archive order.  `tail` lists unlabelled fragments that belong to a 話 by
# fall-through.
BOOKS: list[dict] = [
    {
        "root": "052-Higanbana no Saku Yoru ni",
        "ya": "第一夜",
        "dir": r"052-Higanbana no Saku Yoru ni\彼岸花盛开之夜 第一夜",
        "episodes": [
            ("第一話", ["higan1_opning"]),
            ("第二話", ["higan2_opning"]),
            ("第三話", ["higan3_opning"]),
            ("第四話", ["higan4_opning"]),
            ("第五話", ["higan5_opning"]),
            ("第六話", ["higan6_opning"]),
            ("第七話", ["higan7_opning"]),
        ],
    },
    {
        "root": "52001-Higanbana no Saku Yoru ni - Dai Ni Ya",
        "ya": "第二夜",
        "dir": r"52001-Higanbana no Saku Yoru ni - Dai Ni Ya\彼岸花盛开之夜 第二夜",
        "episodes": [
            ("第一話", ["higan1_opning"]),
            ("第二話", ["higan2_opning"]),
            ("第三話", ["higan3_opning", "ry"]),      # 鏡の世界の毬枝, fall-through
            ("第四話", ["higan4_opning"]),
            ("第五話", ["higan5_opning"]),
            ("第六話", ["higan6_opning"]),
            ("第七話", ["higan7_opning"]),
            ("番外編　鏡のキョウさま", ["higan_extra_opning", "da"]),
        ],
    },
]

TAIL_LABELS = ["eye1", "eye2", "eye11", "eye12", "r_exit2_ep5", "introduction_flg", "jump_start"]


# ---------------------------------------------------------------------------
# script → records, each tagged with the `*label` it was read under
# ---------------------------------------------------------------------------
def walk(text: str) -> list[dict]:
    """`engine_nscripter.parse_script`, one label annotation per record.

    The loop is copied on purpose: the label of a record is only known where the
    line is read and `parse_script` does not expose it.  `main()` asserts that
    stripping `label`/`line` reproduces `parse_script` exactly, so the copy
    cannot drift unnoticed.
    """
    out: list[dict] = []
    label = ""
    speaker = ""
    in_define = False
    pending_name = ""
    pending: list[str] = []

    def emit_rec(kind: str, text_: str, spk: str = "", line: int = 0) -> None:
        out.append({"kind": kind, "speaker": spk, "text": text_, "label": label, "line": line})

    for n, raw in enumerate(text.splitlines(), 1):
        s = raw.rstrip("\r").strip()
        if "\ufffd" in s:
            continue
        if pending:
            pending.append(s)
            if not s.endswith(","):
                for opt in NS.parse_choices(" ".join(pending)):
                    emit_rec("choice", opt, line=n)
                pending = []
            continue
        if s.startswith(";"):
            m = NS.COMMENT_SPEAKER.match(s)
            if m:
                pending_name = m.group(1).strip()
            continue
        if not s or s[0] in ";*" or s.startswith("//"):
            if s.startswith("*"):
                label = s[1:].split()[0] if len(s) > 1 else ""
                in_define = label.lower() in ("define", "config", "header")
            continue
        if in_define:
            continue
        if s == "\\":
            emit_rec("pagebreak", "", line=n)
            continue
        m = NS.SPEAKER.match(s)
        if m:
            speaker = m.group(1).strip()
            rest = NS.strip_inline(m.group(2).strip().strip('"'))
            if rest:
                emit_rec("text", rest, speaker, n)
            continue
        cm = NS.CMD.match(s)
        if cm:
            token = cm.group(0).strip().strip(",").lower()
            if token in ("select", "selgosub", "selnum", "csel", "sellabel"):
                if not s.endswith(","):
                    for opt in NS.parse_choices(s):
                        emit_rec("choice", opt, line=n)
                else:
                    pending = [s]
                continue
            continue
        if s.startswith('"') and s.endswith('"') and len(s) > 1:
            s = s[1:-1]
        body_text = NS.strip_inline(s)
        if (
            not body_text
            or body_text in NS.UI_LINES
            or NS.UI_PAT.match(body_text)
            or NS.UI_SKIP_PAT.match(body_text)
            or NS.JUNK_PAT.match(body_text)
        ):
            continue
        m_route = re.search(r'"?\s*,\s*\*([A-Za-z0-9_]+)\s*,?\s*$', body_text)
        body_text = re.sub(r'"?\s*,\s*\*[A-Za-z0-9_]+.*$', "", body_text).strip().strip('"').strip()
        if not body_text:
            continue
        m_id = re.match(r"^([a-z][a-z0-9_]{1,10})(?=[「『（(])", body_text)
        if m_id and pending_name:
            body_text = body_text[m_id.end():].lstrip()
            emit_rec("speech", body_text, pending_name, n)
            continue
        emit_rec("choice" if m_route else "text", body_text, pending_name or speaker, n)
    return out


def load_script(book: dict) -> tuple[str, list[dict]]:
    path = EXTRACT / book["dir"] / "nscript.dat"
    if not path.exists():
        raise SystemExit(f"missing {path}")
    text = NS.trim_leading_system(NS.decode_nsc(path.read_bytes()))
    recs = walk(text)
    ref = NS.parse_script(text)
    if len(recs) != len(ref):
        raise SystemExit(f"{book['root']}: walk {len(recs)} != parse_script {len(ref)}")
    for a, b in zip(recs, ref):
        if (a["kind"], a["speaker"], a["text"]) != (b["kind"], b["speaker"], b["text"]):
            raise SystemExit(f"{book['root']}: walk drifted at line {a['line']}")
    return text, recs


def label_span(recs: list[dict]) -> list[tuple[str, int, int]]:
    """[(label, first_record, end_record)] in script order."""
    spans: list[tuple[str, int, int]] = []
    for i, rec in enumerate(recs):
        if not spans or spans[-1][0] != rec["label"]:
            spans.append((rec["label"], i, i + 1))
        else:
            spans[-1] = (spans[-1][0], spans[-1][1], i + 1)
    return spans


def align(book: dict, recs: list[dict]) -> list[tuple[str, dict]]:
    """[(label, record)] for every record that survives `emit.normalise`.

    A standalone `\\` line becomes a `pagebreak` under the current parser.  The
    shipped 52001 book predates that and holds no pagebreak at all (052 has no
    such line), and a pagebreak carries no characters, so they are skipped here
    rather than injected: the new book keeps the same 段/字 as the old one.
    """
    kept: list[tuple[str, dict]] = []
    skipped = 0
    for rec in recs:
        body, _status = emit.normalise([{k: v for k, v in rec.items() if k in ("kind", "speaker", "text")}])
        for norm in body:
            if norm["kind"] == "pagebreak" and not norm["text"]:
                skipped += 1
                continue
            kept.append((rec["label"], norm))
    if skipped:
        print(f"   ({book['root']}: {skipped} 個の `\\` 改ページ行は本文文字を持たないため除外)")
    book_recs = json.loads((RECORDS / f"{book['root']}.json").read_text(encoding="utf-8"))["records"]
    if len(kept) != len(book_recs):
        raise SystemExit(f"{book['root']}: aligned {len(kept)} records, book has {len(book_recs)}")
    for (label, norm), old in zip(kept, book_recs):
        if (norm["kind"], norm["speaker"], norm["text"]) != (old["kind"], old["speaker"], old["text"]):
            raise SystemExit(f"{book['root']}: mismatch under *{label}: {norm['text'][:30]!r} != {old['text'][:30]!r}")
    return kept


def build(book: dict) -> dict:
    src = json.loads((RECORDS / f"{book['root']}.json").read_text(encoding="utf-8"))
    text, raw = load_script(book)
    kept = align(book, raw)

    # label -> the book records it owns, in script order
    by_label: dict[str, list[dict]] = {}
    order: list[str] = []
    for label, rec in kept:
        if label not in by_label:
            by_label[label] = []
            order.append(label)
        by_label[label].append(rec)

    out: list[dict] = []
    part_title = f"第一部　{book['ya']}"
    out.append({"kind": "part", "speaker": "", "text": part_title})
    used: set[str] = set()
    for sec_title, labels in book["episodes"]:
        missing = [l for l in labels if l not in by_label]
        if missing:
            raise SystemExit(f"{book['root']}: label(s) {missing} carry no record")
        out.append({"kind": "pagebreak", "speaker": "", "text": ""})
        out.append(
            {
                "kind": "section",
                "speaker": "",
                "text": f"{sec_title}　（{'+'.join(labels)}）",
            }
        )
        for label in labels:
            used.add(label)
            out.extend(by_label[label])

    tail = [l for l in order if l not in used]
    tail_recs = [r for l in tail for r in by_label[l]]
    if tail_recs:
        out.append({"kind": "part", "speaker": "", "text": "付録　脚本末尾の残留テキスト（削らずに退避）"})
        out.append({"kind": "pagebreak", "speaker": "", "text": ""})
        out.append(
            {
                "kind": "section",
                "speaker": "",
                "text": "システム変数・コマンド断片（*" + " / *".join(tail) + "）",
            }
        )
        for rec in tail_recs:
            out.append(rec)

    def text_kinds(rs: list[dict]) -> list[tuple[str, str, str]]:
        return [(r["kind"], r.get("speaker") or "", r["text"]) for r in rs if r["kind"] in emit.TEXT_KINDS]

    before = text_kinds(src["records"])
    after = text_kinds(out)
    if Counter(before) != Counter(after):
        lost = Counter(before) - Counter(after)
        added = Counter(after) - Counter(before)
        raise SystemExit(f"{book['root']}: body changed: lost={list(lost)[:3]} added={list(added)[:3]}")
    chars_before = sum(len(t) for _k, _s, t in before)
    chars_after = sum(len(t) for _k, _s, t in after)
    if chars_before != chars_after or chars_after != src["stats"]["chars"]:
        raise SystemExit(f"{book['root']}: chars {chars_before} -> {chars_after}, stats {src['stats']['chars']}")

    path = emit.write_book(
        root=f"{book['root']}-tree",
        records=out,
        file=src["file"],
        codec=src["codec"],
        engine=src["engine"],
        tag=src["tag"],
        note=(
            f"{book['ya']}：按脚本自带的 話 ラベル（*higanN_opning）与 %scenario_Number 菜单（1→7）重排；"
            "原本是脚本物理顺序（第一夜 1-5,7,6 / 第二夜 2,6,4,5,3,1,7,番外）。"
            "本文记录原样搬迁，字数差 0。"
        ),
        title=f"{HIGAN}　{book['ya']}",
    )
    written = json.loads(path.read_text(encoding="utf-8"))
    got = emit.stats(written["records"])
    if got["chars"] != src["stats"]["chars"] or got["records"] != src["stats"]["records"]:
        raise SystemExit(f"{book['root']}: written book differs: {got} vs {src['stats']}")

    spans = label_span(raw)
    print(f"\n== {book['root']}-tree  {book['ya']}")
    print(f"   段 {len(before)} / 字 {chars_before} -> 段 {len(after)} / 字 {chars_after}  (差 {chars_after - chars_before})")
    for sec_title, labels in book["episodes"]:
        n = sum(len(by_label[l]) for l in labels)
        c = sum(len(r["text"]) for l in labels for r in by_label[l])
        print(f"   {sec_title:<12} {'+'.join(labels):<24} 段{n:>5} 字{c:>7}")
    if tail_recs:
        print(f"   付録         {'/'.join(tail):<24} 段{len(tail_recs):>5} 字{sum(len(r['text']) for r in tail_recs):>7}")

    return {
        "root": book["root"],
        "ya": book["ya"],
        "script_order": [lab for lab, _a, _b in spans if lab in by_label or lab in TAIL_LABELS],
        "episode_order": [{"section": t, "labels": l} for t, l in book["episodes"]],
        "records": len(before),
        "chars": chars_before,
        "char_delta": chars_after - chars_before,
        "tail_labels": tail,
        "by_episode": {
            t: {"records": sum(len(by_label[l]) for l in ls),
                "chars": sum(len(r["text"]) for l in ls for r in by_label[l])}
            for t, ls in book["episodes"]
        },
    }


def main() -> int:
    # Only `struct_totono.json` may be written this round, so the Higanbana
    # evidence is printed here and copied into
    # `data/剧情结构_Totono与Higanbana.md` instead of a second trial file.
    print("== Higanbana structure")
    print("   話順 は各 nscript.dat の `%scenario_Number` メニュー（1→7）から取得")
    for book in BOOKS:
        build(book)
    print("\n   (evidence -> data/剧情结构_Totono与Higanbana.md)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
