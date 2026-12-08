#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Rebuild 075-Fatal Twelve as a label-level tree with zero prose loss.

Evidence, read back from `game/scenario.rpa`:

* the project is 001..012 + endings; each chapter file is one round of the
  選定 (the twelve-player selection), and carries a `senteiN` label: 001→1,
  002→2, … 011_02→11, 012_01F→12, so the label number *is* the round order;
* inside a chapter the flow is `f00N` → Menu → `f00N.sK_1` / `.sK_2` (the two
  branches) → `f00N.sK_end` (the merge) → next menu; chapter 008 has three
  branches (`s1_1..s1_3`), chapter 009 has `s1_end_1`/`s1_end_2` plus the
  `root_E`/`route_D` forks that can `jump` to `fBAD_02`/`fBAD_03`;
* chapter 011 forks again into `011_01F/G/H` (jumped from `f011_01.s2_*`) and
  `011_02GH`; chapter 012 forks into `012_01F` / `012_01GH`, and 012_02
  `jump fTRUE`; the endings are `fBAD_01..04`, `fUNHAPPY`, `fMIHARU`,
  `fTRUE`, plus `fNG_plus` which `jump f001` (second-playthrough opener).

The flat record was written in `.rpa` index order, i.e. chapters scrambled
(004, 011_01G, 005_2, …). This builder re-orders the *same* records into
001..012 + endings and cuts sections at the labels. A label is located by
matching the head of its AST block against the flat record, so nothing is
re-extracted; conservation is asserted at the end.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import engine_renpy as RN  # noqa: E402
import engine_renpy_ast as RA  # noqa: E402
import extract_renpy as ER  # noqa: E402
from emit import TEXT_KINDS, write_book  # noqa: E402

ROOT = "075-Fatal Twelve"
TREE = "075-Fatal Twelve-tree"
SRC = Path(__file__).resolve().parent.parent / "data" / "nitro_records" / f"{ROOT}.json"
ARCHIVE = Path(r"F:\Galgame\_extract\075-Fatal Twelve\Fatal Twelve\game\scenario.rpa")

# chapter short name -> part title; FILES fixes the per-chapter file order
PARTS: list[tuple[str, str]] = [
    ("001", "第一部　第一輪（001）"),
    ("002", "第二部　第二輪（002）"),
    ("003", "第三部　第三輪（003）"),
    ("004", "第四部　第四輪（004）"),
    ("005", "第五部　第五輪（005_1・005_2）"),
    ("006", "第六部　第六輪（006）"),
    ("007", "第七部　第七輪（007_1・007_2）"),
    ("008", "第八部　第八輪（008）"),
    ("009", "第九部　第九輪（009）"),
    ("010", "第十部　第十輪（010）"),
    ("011", "第十一部　第十一輪（011）"),
    ("012", "第十二部　第十二輪（012）"),
]
FILES: list[tuple[str, str]] = [
    ("001", "001"), ("002", "002"), ("003", "003"), ("004", "004"),
    ("005", "005_1"), ("005", "005_2"), ("006", "006"),
    ("007", "007_1"), ("007", "007_2"), ("008", "008"), ("009", "009"),
    ("010", "010"), ("011", "011_01"), ("011", "011_01F"), ("011", "011_01G"),
    ("011", "011_01H"), ("011", "011_02"), ("011", "011_02GH"),
    ("012", "012_01F"), ("012", "012_01GH"), ("012", "012_02"),
]
ENDING_TITLE = "第十三部　结局群与附加"
ENDINGS: list[str] = ["BAD_END_01", "BAD_END_02", "BAD_END_03", "BAD_END_04",
                      "UNHAPPY_END", "MIHARU_END", "TRUE_END", "NG_plus"]
NOTES = {
    "005": "▸ 第五輪由两个脚本组成：005_1 → 005_2，選定 5 在 005_2。",
    "007": "▸ 第七輪由两个脚本组成：007_1 → 007_2，選定 7 在 007_2。",
    "011": ("▸ 第十一輪的分歧：f011_01 的菜单（返事をする／返事はできない）→ s1_1／s1_2 "
            "→ 再一层菜单（海晴と付き合う／付き合えない）→ s2_1／s2_2，两条支线分别 jump "
            "到 f011_01F／f011_01G／f011_01H（三条都印出），汇合到 f011_02 的 選定 11，"
            "再分出 f011_02GH。"),
    "012": ("▸ 第十二輪的分歧：f012_01F（凛火线，含 選定 12）与 f012_01GH（另一支，"
            "jump fBAD_04／fMIHARU／fUNHAPPY），两支都汇入 f012_02 → jump fTRUE。"),
}
ENDING_NOTE = ("▸ 结局群：四个 BAD END、UNHAPPY／MIHARU／TRUE、以及 NG+ 开场，"
               "都只做 call set_replay + jump 收束，彼此没有上下游关系。")
# per-script notes for branches that are reached by a bare `jump` (no Menu node)
FILE_NOTES = {
    "011_01F": "▸ 第十一輪第三层分歧：F 支（与 G／H 互斥，三支都印出）",
    "011_01G": "▸ 第十一輪第三层分歧：G 支（与 F／H 互斥）",
    "011_01H": "▸ 第十一輪第三层分歧：H 支（与 F／G 互斥）",
    "011_02GH": "▸ 選定 11 之后的分支：GH 版（另一版在 f011_02 里）",
    "012_01GH": "▸ 第十二輪的另一支：GH（与 f012_01F 互斥）",
    "NG_plus": "▸ NG+ 开场：正文读完 jump f001，二周目从这里起",
}


def norm(recs: list[dict]) -> list[tuple[str, str, str]]:
    """Prose-only fingerprint, comparable between the record and the AST walk."""
    return [(r["kind"], ER.clean_speaker(r.get("speaker", "")), r["text"])
            for r in recs if r.get("text") and r["kind"] in TEXT_KINDS]


def chars(recs: list[dict]) -> int:
    return sum(len(r["text"]) for r in recs if r["kind"] in TEXT_KINDS)


def scan(node, seen: set[int], labels: list, menus: list, depth: int = 0) -> None:
    if depth > 60 or node is None:
        return
    if isinstance(node, (list, tuple)):
        for x in node:
            scan(x, seen, labels, menus, depth + 1)
        return
    if not isinstance(node, RA.Stub):
        return
    if id(node) in seen:
        return
    seen.add(id(node))
    kind = type(node).__name__
    if kind == "Label":
        labels.append(node)
    elif kind == "Menu":
        pairs: list[tuple[str, str]] = []
        for it in getattr(node, "items", None) or []:
            if not (isinstance(it, (list, tuple)) and len(it) >= 3):
                continue
            cap = it[0] if isinstance(it[0], str) else ""
            tgt: list[str] = []

            def jumps(nd, d=0):
                if d > 24 or nd is None:
                    return
                if isinstance(nd, (list, tuple)):
                    for x in nd:
                        jumps(x, d + 1)
                    return
                if not isinstance(nd, RA.Stub):
                    return
                if type(nd).__name__ == "Jump":
                    tgt.append(str(getattr(nd, "target", "")))
                for v in list(nd.__dict__.values()):
                    if isinstance(v, (RA.Stub, list, tuple)):
                        jumps(v, d + 1)

            jumps(it[2])
            if cap and tgt:
                pairs.append((cap.replace("\\", ""), tgt[0]))
        if pairs:
            menus.append(pairs)
    for v in list(node.__dict__.values()):
        if isinstance(v, (RA.Stub, list, tuple)):
            scan(v, seen, labels, menus, depth + 1)


def label_layout(node, seen: set[int]) -> tuple[list, list]:
    labels: list = []
    menus: list = []
    scan(node, seen, labels, menus)
    return labels, menus


def assign(slice_n: list[tuple[str, str, str]], labels: list) -> list[dict]:
    """Boundaries for each label, located by matching the head of its block."""
    rows = []
    for lab in labels:
        block: list[dict] = []
        RA.walk(getattr(lab, "block", None), block)
        got = norm(block)
        if got:
            rows.append({"name": getattr(lab, "name", ""), "own": got, "start": 0})
    cursor = 0
    for row in rows:
        head = row["own"][:4]
        start = None
        for i in range(cursor, len(slice_n) - len(head) + 1):
            if slice_n[i:i + len(head)] == head:
                start = i
                break
        row["start"] = cursor if start is None else start
        cursor = row["start"] + 1
    for i in range(1, len(rows)):
        rows[i]["start"] = max(rows[i]["start"], rows[i - 1]["start"])
    return rows


def tag_of(name: str, fork: dict[str, list[tuple[str, str]]]) -> str:
    tail = name.rsplit(".", 1)[-1]
    tags = []
    if tail.startswith("sentei"):
        tags.append("選定")
    elif name in fork:
        tags.append("分歧支")
    elif "_end" in tail:
        tags.append("合流")
    elif tail.startswith(("route_", "root_")):
        tags.append("路线分歧")
    return "　· ".join(tags)


def main() -> int:
    raw = ARCHIVE.read_bytes()
    idx = RN.read_index(raw)
    rec = json.loads(SRC.read_text(encoding="utf-8"))["records"]
    flat = norm(rec)

    # ---- 1. cut the flat record into per-file slices, in .rpa index order
    cursor = 0
    slices: dict[str, list[dict]] = {}
    for path, segs in idx.items():
        stem = Path(path).stem
        blob = b"".join(raw[o:o + ln] for o, ln in segs)
        ast = RA.load_ast_bytes(blob)
        body = ast[1] if isinstance(ast, tuple) and len(ast) == 2 else ast
        whole: list[dict] = []
        RA.walk(body, whole)
        got = norm(whole)
        if not got:
            continue
        if flat[cursor:cursor + len(got)] != got:
            raise SystemExit(f"{stem}: record order does not follow the .rpa index")
        slices[stem] = rec[cursor:cursor + len(got)]
        cursor += len(got)
    if cursor != len(flat):
        raise SystemExit(f"slice mismatch: {cursor} != {len(flat)}")

    # ---- 2. per-file label layout + menu targets
    per_file: dict[str, dict] = {}
    for path, segs in idx.items():
        stem = Path(path).stem
        if stem not in slices:
            continue
        blob = b"".join(raw[o:o + ln] for o, ln in segs)
        ast = RA.load_ast_bytes(blob)
        body = ast[1] if isinstance(ast, tuple) and len(ast) == 2 else ast
        labels, menus = label_layout(body, set())
        rows = assign(norm(slices[stem]), labels)
        fork: dict[str, list[tuple[str, str]]] = {}
        for m in menus:
            for _, tgt in m:
                fork.setdefault(tgt, m)
        per_file[stem] = {"rows": rows, "fork": fork, "slice": slices[stem]}

    # ---- 3. emit in story order
    flat_chars = chars(rec)
    records: list[dict] = []
    emitted: list[str] = []
    part_rows: list[tuple[str, int, int, int, int]] = []

    def emit_file(stem: str) -> None:
        info = per_file[stem]
        emitted.append(stem)
        sl = info["slice"]
        rows = info["rows"]
        fork = info["fork"]
        if stem in FILE_NOTES:
            records.append({"kind": "section", "speaker": "", "text": FILE_NOTES[stem]})
        if not rows:  # no label at all: print under one heading
            records.append({"kind": "section", "speaker": "",
                            "text": f"{stem}（{len(sl)} 段）"})
            records.extend(sl)
            return
        bounds = [r["start"] for r in rows] + [len(sl)]
        if bounds[0] > 0:  # script header prose, before the first label
            bounds[0] = 0
        used_menus: set[int] = set()
        for i, row in enumerate(rows):
            start, nxt = bounds[i], bounds[i + 1]
            name = row["name"]
            tail = name.rsplit(".", 1)[-1]
            menu = fork.get(name)
            if menu is not None and len(menu) >= 2 and id(menu) not in used_menus:
                used_menus.add(id(menu))
                opts = "　".join(
                    f"{'①②③④⑤'[j] if j < 5 else str(j + 1)} {cap} → {tlt}"
                    for j, (cap, tlt) in enumerate(menu[:4]))
                records.append({"kind": "section", "speaker": "", "text":
                                f"▸ 分歧点 {name.rsplit('.', 1)[0]}：{opts}"
                                f"（支线都印出，读完回到 {name.rsplit('.', 1)[0]}.…_end）"})
            tag = tag_of(name, fork)
            records.append({"kind": "section", "speaker": "", "text":
                            f"{name}（{max(0, nxt - start)} 段）" + (f"　· {tag}" if tag else "")})
            records.extend(sl[start:nxt])

    def emit_part(title: str, stems: list[str], note: str, short: str) -> None:
        at = len(records)
        records.append({"kind": "part", "speaker": "", "text": title})
        for stem in stems:
            emit_file(stem)
        body = records[at:]
        nlab = sum(len(per_file[s]["rows"]) for s in stems)
        nrec = sum(1 for r in body if r["kind"] in TEXT_KINDS)
        records.insert(at + 1, {"kind": "section", "speaker": "", "text":
                                f"{short}：{len(stems)} 脚本 / {nlab} 个 label / "
                                f"{nrec} 段 / {chars(body)} 字"
                                + (f"　（{' → '.join(stems)}）"
                                   if 2 <= len(stems) <= 6 else "")})
        if note:
            records.insert(at + 2, {"kind": "section", "speaker": "", "text": note})
        part_rows.append((title, len(stems), nlab, nrec, chars(body)))

    for short, title in PARTS:
        emit_part(title, [f for c, f in FILES if c == short], NOTES.get(short, ""), short)
    emit_part(ENDING_TITLE, ENDINGS, ENDING_NOTE, "结局群")

    tree_chars = chars(records)
    out_prose = norm(records)
    same_multiset = sorted(flat) == sorted(out_prose)
    once = sorted(emitted) == sorted(per_file) and len(emitted) == len(per_file)
    print(f"prose: src={flat_chars} out={tree_chars} delta={tree_chars - flat_chars}")
    print(f"multiset_equal={same_multiset} files_emitted_once={once} "
          f"({len(emitted)}/{len(per_file)})")
    for title, nf, nl, nr, ch in part_rows:
        print(f"  {title:<36s} {nf:2d} 脚本 {nl:3d} label {nr:6d} 段 {ch:7d} 字")
    if tree_chars != flat_chars or not same_multiset or not once:
        raise SystemExit("conservation failed")

    out = write_book(
        root=TREE,
        records=records,
        file="renpy:scenario.rpa",
        codec="utf-8",
        engine="renpy",
        tag="生肉",
        note=("Ren'Py label 重排：001–012 十二轮選定 + 结局群；正文逐段取自 "
              "075-Fatal Twelve.json，仅调序与加标题，未增删"),
    )
    report = {
        "root": TREE,
        "source": ROOT,
        "parts": [{"part": t, "files": nf, "labels": nl, "records": nr, "chars": ch}
                  for t, nf, nl, nr, ch in part_rows],
        "flat_chars": flat_chars,
        "tree_chars": tree_chars,
        "char_delta": tree_chars - flat_chars,
        "prose_multiset_equal": same_multiset,
        "files_emitted_once": once,
        "files": {"record": str(out)},
    }
    # no engine_trials report for this title (scope: only struct_trino.json);
    # the same numbers go into data/剧情结构_Fatal Twelve.md
    print(json.dumps({k: v for k, v in report.items() if k != "parts"},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
