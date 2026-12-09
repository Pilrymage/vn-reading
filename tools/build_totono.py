#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""029-Totono (君と彼女と彼女の恋。, N2System) — 周回 / 章 re-ordering.

Why the flat book is wrong
--------------------------
`extract_nitronpa.py` emits one `part` per `.nss` in archive order, so the book
is 586 script files back to back with a raw filename (`a0111`) as the heading.
That is the *file* order, not the story order:

  * 586 nav branches, 99 % of them named like a source file;
  * the four route blocks (`a` / `b` / `c` / `d` / `e`) run together, so the
    loop the game is built on is invisible;
  * `a9201` (an ending) sits before `b0112` (a second-loop variant), and the
    archive ends with `function_diary`, an in-game diary, treated as a script.

What the scripts actually say
-----------------------------
Read as code ([`build_totono_probe.py`](build_totono_probe.py) prints it):

  * every `.nss` declares its neighbours in its own banner — `//前ファイル` /
    `//次ファイル` — and repeats the wiring in `$GameName = "x.nss"` under a
    labelled `if` (`//分岐 "flアオイ迎える"がある "c4122.nss"`);
  * the A chain is linear from `a0001` to `a7233` (which sets `#a_route` and
    hands over to `z1111`, the title);
  * `b*` files are re-takes of the same-numbered `a*` scenes, entered only once
    a flag such as `gflＳＩＭカード盗難` exists — i.e. the second loop;
  * `c*`/`d*` split at `flアオイ迎える` (`c4122` when set, `d4171` when not) and
    `c7143` sets `#c_route`, the flag that unlocks the meta title screen
    (`0_boot.TotonoTitle()` → `#TitleOn=2` → メタ導入);
  * `e*` is the meta chain: it is entered from `b0112` (`e0113`), sets
    `#e_route_first` at `e3211`, and `#complete` at `e1167c/e1167d`;
  * `function_diary` is ミユキ's diary, read in-game when `#diary_read` holds
    (`e1135`), not a script file at all.

So the tree is one trunk plus loop variants:

    第一部  A route      a0 a1 a2 a3 a5 a6 a7 + a9 (endings)
    第二部  B scenes     the 9 re-takes, each replacing a same-numbered a scene
    第三部  C route      c2 … c7   (アオイ accepted side; ends by setting #c_route)
    第四部  D route      d3 d4 d6 d7 (アオイ refused side, ミユキ confession)
    第五部  E route      e0 e1 e2 e3 (meta / 永遠の日常) + the diary
    付録                  complete-clear joke scenes, debug screen, stray text

Nothing is rewritten: the body of each scene is the record list already in
`029-Totono.json`, moved as a unit.  The script guarantees the character count is
unchanged and re-checks it after `write_book`, so a re-order can never silently
eat a line.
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

DATA = TOOLS.parent / "data"
RECORDS = DATA / "nitro_records"
SRC = RECORDS / "029-Totono.json"
OUT = RECORDS / "029-Totono-tree.json"
TRIAL = DATA / "engine_trials" / "struct_totono.json"

TITLE = "君と彼女と彼女の恋。"
NOTE = (
    "周回別に再編：A ルート（a0–a7＋a9 結末）／B 差分（b, 二周目）/ "
    "C ルート（c2–c7, アオイ受容側）/ D ルート（d3–d7, ミユキ側）/ "
    "E ルート（e0–e3, メタ・永遠の日常）／付録（クリア後おまけ・日記・デバッグ画面）。"
    "本文は 029-Totono.json の記録をそのまま移しただけで、字数差 0。"
)

STEM_RE = re.compile(r"^([a-z]+)_?(\d*)([a-z0-9_]*)$")

# ---------------------------------------------------------------------------
# The tree.  Section titles carry the stem range so every section can be
# cross-checked against the script without opening the book.
# ---------------------------------------------------------------------------
PARTS: list[tuple[str, str, list[tuple[str, str]]]] = [
    # (part title, selector, [(section title template, group key)])
    (
        "第一部　一周目　Aルート（共通主線）",
        "a",
        [],
    ),
    (
        "第二部　二周目差分　Bシーン（A と同一時系列の別版）",
        "b",
        [],
    ),
    (
        "第三部　アオイ受容側　Cルート",
        "c",
        [],
    ),
    (
        "第四部　アオイ拒否側　Dルート（ミユキへの告白）",
        "d",
        [],
    ),
    (
        "第五部　メタ篇　Eルート（永遠の日常・世界改変）",
        "e",
        [],
    ),
]

A_CHAPTER_NOTE = {
    "0": "序章",
    "1": "第一章",
    "2": "第二章",
    "3": "第三章",
    "5": "第五章",
    "6": "第六章",
    "7": "第七章",
    "9": "結末（エンディング分岐）",
}
B_NOTE = "二周目差分"
DIARY_STEM = "function_diary"

# appendix: (section title, stems)
APPENDIX: list[tuple[str, list[str]]] = [
    ("おまけ　完全攻略後（f0112 / f1111 / f1112a / f1112b）", ["f0112", "f1111", "f1112a", "f1112b"]),
    (
        "おまけ　季節・再会ボイス（z2111–z2220）",
        [
            "z2111", "z2112", "z2113", "z2114",
            "z2211", "z2212", "z2213", "z2214", "z2215",
            "z2216", "z2217", "z2218", "z2219", "z2220",
        ],
    ),
    (
        "おまけ　アオイの電波断片（z9001–z9101）",
        [
            "z9001", "z9011", "z9021", "z9031", "z9041",
            "z9051", "z9061", "z9071", "z9081", "z9091", "z9101",
        ],
    ),
    ("システム警告　セーブ・ロード禁止（z9200）", ["z9200"]),
    ("ミユキの日記　function_diary（#diary_read で開く）", [DIARY_STEM]),
    ("システム側の残留テキスト　function / a0000debug", ["function", "a0000debug"]),
]


def sort_key(stem: str) -> tuple[int, str]:
    m = STEM_RE.match(stem)
    if not m:
        return (10**9, stem)
    return (int(m.group(2) or 0), m.group(3))


def load_blocks() -> list[tuple[str, list[dict]]]:
    d = json.loads(SRC.read_text(encoding="utf-8"))
    blocks: list[tuple[str, list[dict]]] = []
    for rec in d["records"]:
        if rec["kind"] == "part":
            blocks.append((rec["text"], []))
        else:
            if not blocks:
                raise SystemExit("body before the first part record")
            blocks[-1][1].append(rec)
    return blocks


def build_sections(blocks: list[tuple[str, list[dict]]]) -> list[tuple[str, list[tuple[str, list[str]]]]]:
    """[(part, [(section, stems)])] — every stem exactly once."""
    by_prefix: dict[str, list[str]] = {}
    reserved = {s for _t, stems in APPENDIX for s in stems}
    for stem, _recs in blocks:
        if stem in reserved:
            continue
        by_prefix.setdefault(stem[0], []).append(stem)
    by_prefix_all = [s for s, _r in blocks]

    tree: list[tuple[str, list[tuple[str, list[str]]]]] = []
    for part_title, prefix, _ in PARTS:
        stems = sorted(by_prefix.get(prefix, []), key=sort_key)
        if not stems:
            continue
        if prefix == "b":
            sections = [
                (f"{s}　{B_NOTE}（{s[1]}章の同番シーンを差し替え）", [s]) for s in stems
            ]
        else:
            buckets: dict[str, list[str]] = {}
            for s in stems:
                buckets.setdefault(s[1], []).append(s)
            sections = []
            for digit in sorted(buckets):
                group = buckets[digit]
                note = A_CHAPTER_NOTE.get(digit, "") if prefix == "a" else ""
                label = f"章{digit}" + (f"　{note}" if note else "")
                sections.append(
                    (f"{label}（{group[0]}–{group[-1]}）", group)
                )
        tree.append((part_title, sections))

    known = set(by_prefix_all)
    appendix = [
        (title, [s for s in stems if s in known]) for title, stems in APPENDIX
    ]
    appendix = [(t, s) for t, s in appendix if s]
    if appendix:
        tree.append(("付録　本体外のテキスト（削らずに退避）", appendix))
    return tree


def main() -> int:
    d = json.loads(SRC.read_text(encoding="utf-8"))
    blocks = load_blocks()
    recs_of = dict(blocks)
    stems = [s for s, _ in blocks]
    if len(stems) != len(set(stems)):
        raise SystemExit("duplicate script stem in the source book")

    tree = build_sections(blocks)

    planned = [s for _p, secs in tree for _t, group in secs for s in group]
    missing = set(stems) - set(planned)
    extra = set(planned) - set(stems)
    if missing or extra:
        raise SystemExit(f"structure does not cover the book: missing={sorted(missing)} extra={sorted(extra)}")
    if len(planned) != len(stems):
        raise SystemExit("a script is listed twice in the structure")

    out: list[dict] = []
    for part_title, sections in tree:
        out.append({"kind": "part", "speaker": "", "text": part_title})
        for sec_title, group in sections:
            # a pagebreak keeps one 話/章 per EPUB chapter (make_epub groups by
            # 400 records and would otherwise cut a chapter in half)
            out.append({"kind": "pagebreak", "speaker": "", "text": ""})
            out.append({"kind": "section", "speaker": "", "text": sec_title})
            for stem in group:
                out.extend(recs_of[stem])

    # ---- invariants -------------------------------------------------------
    def text_kinds(rs: list[dict]) -> list[tuple[str, str, str]]:
        return [(r["kind"], r.get("speaker") or "", r["text"]) for r in rs if r["kind"] in emit.TEXT_KINDS]

    before = text_kinds([r for _s, rs in blocks for r in rs])
    after = text_kinds(out)
    if Counter(before) != Counter(after):
        lost = Counter(before) - Counter(after)
        added = Counter(after) - Counter(before)
        raise SystemExit(f"body changed: lost={list(lost)[:3]} added={list(added)[:3]}")
    if len(before) != len(after):
        raise SystemExit(f"record count changed: {len(before)} -> {len(after)}")
    chars_before = sum(len(t) for _k, _s, t in before)
    chars_after = sum(len(t) for _k, _s, t in after)
    if chars_before != chars_after or chars_after != d["stats"]["chars"]:
        raise SystemExit(f"char count changed: {chars_before} -> {chars_after} (stats {d['stats']['chars']})")

    path = emit.write_book(
        root="029-Totono-tree",
        records=out,
        file=d["file"],
        codec=d["codec"],
        engine=d["engine"],
        tag=d["tag"],
        note=NOTE,
        title=TITLE,
    )

    # re-read what was actually written: normalise() may strip or drop a record,
    # and that has to be caught here rather than in the EPUB
    book = json.loads(path.read_text(encoding="utf-8"))
    got = emit.stats(book["records"])
    if got["chars"] != d["stats"]["chars"] or got["records"] != d["stats"]["records"]:
        raise SystemExit(f"written book differs: {got} vs {d['stats']}")
    if (got["speech"], got["narration"]) != (d["stats"]["speech"], d["stats"]["narration"]):
        raise SystemExit(f"speech/narration mix changed: {got} vs {d['stats']}")

    # ---- report -----------------------------------------------------------
    print(f"  parts={len(tree)}  bytes={path.stat().st_size}")
    for part_title, sections in tree:
        n = sum(len(recs_of[s]) for _t, g in sections for s in g)
        c = sum(len(r["text"]) for _t, g in sections for s in g for r in recs_of[s])
        print(f"    {part_title}  sections={len(sections)}  scenes={sum(len(g) for _t, g in sections)}  records={n}  chars={c}")
    print(f"  body: {len(before)} 段 / {chars_before} 字  ->  {len(after)} 段 / {chars_after} 字  (差 {chars_after - chars_before})")

    TRIAL.parent.mkdir(parents=True, exist_ok=True)
    report = {
        "slug": "struct_totono",
        "root": "029-Totono",
        "engine": d["engine"],
        "source": d.get("file") or "nss-1.npa",
        "method": (
            "把 nss.npa 当代码读：每个 .nss 头部/尾部自带 `//前ファイル` / `//次ファイル`，"
            "并在 `$GameName = \"x.nss\"` 上挂着带注释的 if 分支（`//分岐 \"flアオイ迎える\"がある`）。"
            "按 (a|b|c|d|e) 前缀 + 文件名数字定周回与章，再按 `#a_route` / `#c_route` / "
            "`#e_route_first` / `#complete` 的赋值点确认先后。"
        ),
        "flags": {
            "a_route": "a7233 置真（a 链终点，随后 z1111 回标题）",
            "c_route": "c7143 置真，即 gflc；0_boot.TotonoTitle() 见 c_route 出 #TitleOn=2（メタ導入）",
            "e_route_first": "e3211 置真；e 链由 b0112 进入（b0112 分岐 gflc → e0113）",
            "complete": "e1167c / e1167d 置真（全通）",
            "miyuki_true/aoi_true": "结局标记；0_boot 用它决定 #TitleOn=0（リブート後）",
        },
        "forks": [
            "a0111: gflコンプリート → f0112 / gflＳＩＭカード盗難 → b0112",
            "a0113u, b0112: gflc あり → e0113（E ルート入口）、なし → a0113",
            "a4121/c4121: flアオイ迎える あり → c4122、なし → d4171",
            "c7143: #c_route = true（C 路线终点）",
        ],
        "counts": {
            "scripts_with_prose": len(stems),
            "records_before": len(before),
            "records_after": len(after),
            "chars_before": chars_before,
            "chars_after": chars_after,
            "char_delta": chars_after - chars_before,
            "by_prefix_scenes": dict(Counter(s[0] for s in stems)),
        },
        "tree": [
            {
                "part": part_title,
                "sections": [
                    {
                        "section": sec_title,
                        "scenes": group,
                        "records": sum(len(recs_of[s]) for s in group),
                        "chars": sum(len(r["text"]) for s in group for r in recs_of[s]),
                    }
                    for sec_title, group in sections
                ],
            }
            for part_title, sections in tree
        ],
        "open_questions": [
            "a 链在二周目/三周目是否被整体复用：脚本按 $GameName 走，a 段没有周回分支标记，"
            "所以本书把它当共通主干只印一次（符合《树状编书规范》L0 口径）。",
            "d* 34 幕的归属只靠分岐注释（flアオイ迎える がない側）与内容判定，无显式路线旗标。",
            "function.nss 里的 `章ノ一　鬼哭雨夜` 是鬼哭街时期的公共库残留（注释自证），不是本作章名。",
        ],
    }
    TRIAL.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"  -> {TRIAL.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
