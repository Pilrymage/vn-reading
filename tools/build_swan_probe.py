#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe Swan Song's own act / scene / file table, and verify a replay of the book.

The flat book `092-Swan Song.json` is `kirikiri:merged`: every scenario `.ks`
of `data.xp3`, concatenated in **path order**.  It therefore reads like this

    scenario/$~ssa037.ks   (alphabetically first because of the `$~` prefix)
    scenario/endinga.ks
    scenario/endingb.ks
    scenario/ssa001.ks …
    scenario/ssb001.ks …

which is the exact opposite of the story.  What the game declares itself is in
`scenario/scr.ks`, the master script:

    ;□PROLOGO                 [chapter no="1"]   [call storage="ssa001.ks"] …
    ;□ATTO PRIMO SCENA1       [chapter no="2"]   …
    ;□ATTO SECONDO SCENA3 …   ;□Intermezzo (37)  ;□ATTO TERZO … ;□EPILOGO (38)
    *ROOT2 → ssb001..ssb008 (the second route, 妙子's point of view)

so the book's real tree is **幕 (ATTO) → 場 (SCENA, = the game's own chapter
number) → .ks file (= one scene, whose first comment line carries the place and
the time of day: `;//CONTE0006　体育館内部（夜、照明なし）`)**.

This module checks that claim instead of assuming it:

  1. re-runs `engine_kirikiri_ks`'s own reader over the unpacked `data.xp3`
     (xp3brute output) and asserts the replay equals the shipped flat book
     record by record — that is what proves "which record came from which .ks";
  2. parses `scr.ks` into (幕, 場, chapter no, file list) in declaration order;
  3. reads every file's leading `;//` comment as its scene label;
  4. writes data/engine_trials/struct_swan.json with the whole table.

The unpacked scripts are NOT kept in the repo (11 MB of game text); re-create
them with::

    xp3brute unpack "F:\\Galgame\\_extract\\092-Swan Song\\Swan Song\\data.xp3" ^
        "%TEMP%\\swansong_ks" --exe "...\\天鹅之歌·死挽歌.exe" --no-progress

Usage::

    python build_swan_probe.py [unpack-dir]
"""
from __future__ import annotations

import collections
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import emit  # noqa: E402
import engine_kirikiri_ks as K  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
ORIG = DATA / "nitro_records" / "092-Swan Song.json"
TRIAL = DATA / "engine_trials" / "struct_swan.json"
SRC = Path(os.environ.get("SWAN_KS_DIR", Path(os.environ.get("TEMP", ".")) / "swansong_ks"))

ACT = re.compile(r"^;□(.+?)\s*$")
CHAPTER = re.compile(r'\[chapter no=["\']?(\d+)')
CALL = re.compile(r'\[call storage=["\']([^"\']+)["\']')
LABEL = re.compile(r"^\*([A-Za-z_][A-Za-z0-9_]*)")
HEAD_COMMENT = re.compile(r"^;//(.*)$")
TIME = re.compile(r"（[^）]*(夜|昼|朝|夕|明け方|真夜中)[^）]*）")
DESCRIPTIVE = re.compile(r"^(CONTE|背景|イメージ|E\d{4}|ev|TEXT|【)")
# 说话人注释有三种写法，同一个游戏里混着用：
#     ;//【老女】     ;/【田能村】     ;/;/【司】
ANNOT = re.compile(r"^[;/]+\s*【([^】]+)】\s*$|^【([^】]+)】$")
QUOTE = "「『"


def clean_name(raw: str) -> str:
    """Raging Loop 的人名带 ruby 标记：`%rbs房石{ふさいし}%rbe@s%rbs陽明{はるあき}%rbe`。

    共享层 `emit.normalise()` 会把「以 % 开头」或「超过 24 字」的 speaker 一律清空，
    所以平铺本里 19,717 个有名字的消息最后只剩 2,639 个。这里只做「把标记去掉、
    留下汉字」这一步，不猜读音、不改字。
    """
    if not raw:
        return ""
    s = re.sub(r"%rbs([^{}]*)\{[^{}]*\}%rbe", r"\1", raw)
    s = s.replace("@s", "").replace("　", " ").strip()
    s = re.sub(r"%[a-z]{2,4}\d*", "", s)
    return s.strip()


def parse_ks_named(text: str) -> list[dict]:
    """`engine_kirikiri_ks.parse_ks` 的同一套切分，只是 speaker 改从 `【…】` 注释取。

    规则与原函数逐行一致（短行当人名吞掉、`[p]` 当分页、正文一律不改），所以记录条数
    与顺序跟平铺本完全相同；唯一的差别是 speaker。注释只作用于**紧随其后的那一条**
    记录，之后立刻清空——不做「沿用上一句」的继承。
    """
    out: list[dict] = []
    speaker = ""
    pending = ""
    for line in text.splitlines():
        raw = line.rstrip("\r")
        stripped = raw.strip()
        m = ANNOT.match(stripped)
        if m:
            pending = (m.group(1) or m.group(2) or "").strip()
            continue
        if not stripped or K.COMMENT.match(raw) or K.LABEL.match(raw) or K.MACRO.match(raw):
            continue
        if stripped.startswith(("@", "#", "*", "endfunction", "function")):
            continue
        if stripped.startswith("[") and stripped.endswith("]"):
            if "[p]" in stripped.lower():
                out.append({"kind": "pagebreak", "speaker": "", "text": ""})
            continue
        body = K.TAG.sub("", raw).replace("`[", "[").strip()
        if not body:
            continue
        is_name = (
            len(body) <= 12
            and not re.search(r"[。、！？…．，,.]", body)
            and not body.startswith(("「", "『", "（", "("))
            and "　" not in body
        )
        if is_name and not speaker:
            speaker = body
            continue
        if body.startswith(QUOTE[0]) or body.startswith(QUOTE[1]):
            out.append({"kind": "speech", "speaker": pending or speaker, "text": body})
        else:
            out.append({"kind": "narration", "speaker": "", "text": body})
        speaker = ""
        pending = ""
    return [r for r in out if r["kind"] == "pagebreak" or r["text"]]


def read(path: Path) -> str:
    return K.decode(path.read_bytes())


def scene_label(text: str) -> str:
    """The leading `;//…` comments of a .ks — place and time of day, the game's own.

    Staff wrote a storyboard note at the top of each file
    (`;//CONTE0006　体育館内部（夜、照明なし）`, `;//背景　礼拝堂（夜・焚き火付き）`).
    Some files only carry a work note there (`;//竹　sw_011　済`), so the first
    comment that actually describes a place/time wins, and the first one is kept
    as a fallback rather than dropping the file's only label.
    """
    comments: list[str] = []
    for line in text.replace("\r\n", "\n").split("\n")[:60]:
        m = HEAD_COMMENT.match(line.strip())
        if m:
            body = m.group(1).strip()
            if body.startswith("CONTE"):
                body = body[4:].strip()
            if body:
                comments.append(body)
    if not comments:
        return ""
    for c in comments:
        if DESCRIPTIVE.match(c) or TIME.search(c):
            return c
    return comments[0]


def time_tag(label: str) -> str:
    m = TIME.search(label)
    return m.group(1) if m else ""


def parse_scr(text: str) -> list[dict]:
    """`scr.ks` → [{act, chapter, files:[…]}, …] in declaration order.

    Commented-out lines are ignored: `scr.ks` keeps its old route map around as
    `;[chapter no="25"]`, and counting those would invent empty scenes.
    """
    rows: list[dict] = []
    act = ""
    chapter = ""
    route = "main"
    for raw in text.replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        m = LABEL.match(line)
        if m:
            if m.group(1) == "ROOT2":
                # 第二の道（妙子視点）在这里开一个新段：它下面第一句就是
                # `[call storage="ssb001.ks"]`，那时还没遇到新的 `[chapter no=]`，
                # 若不开新行，ssb001 会被并到上一段 EPILOGO 的尾巴上。
                route = "root2"
                act = "第二の道　序"
                chapter = ""
                rows.append({"act": act, "chapter": chapter, "files": [], "route": route})
            continue
        m = ACT.match(line)
        if m and not line.startswith(";====="):
            act = m.group(1)
            continue
        if line.startswith(";"):
            continue  # 注释掉的旧路线图，不算场景
        m = CHAPTER.search(line)
        if m:
            chapter = m.group(1)
            rows.append({"act": act, "chapter": chapter, "files": [], "route": route})
            continue
        m = CALL.search(line)
        if m and rows:
            rows[-1]["files"].append(m.group(1))
    return [r for r in rows if r["files"]]


def main() -> int:
    if not SRC.exists():
        raise SystemExit(f"未找到解包目录 {SRC}；见本文件 docstring 的 xp3brute 命令")
    orig = json.loads(ORIG.read_text(encoding="utf-8"))
    orig_recs = orig["records"]
    orig_c = sum(len(r["text"]) for r in orig_recs)
    print(f"平铺原书：{len(orig_recs)} 段 / {orig_c} 字")

    merged = K.collect_from_dir(SRC)
    print(f"解包目录 .ks {len(merged)} 个")
    story = {n: v for n, v in merged.items() if "scenario" in n.lower() and "macro" not in n.lower()}
    print(f"其中 scenario/ 且非 macro：{len(story)} 个")

    # --- 1. 回放：按 engine_kirikiri_ks.main() 的同一顺序逐文件解析 ----------
    per_file: dict[str, list[dict]] = {}
    for name in sorted(story):
        per_file[name] = [r for r in K.parse_ks(story[name][0]) if r["text"]]
    replay: list[dict] = []
    for name in sorted(story):
        replay.extend(per_file[name])
    norm, _st = emit.normalise(replay)
    same = len(norm) == len(orig_recs) and all(
        a["kind"] == b["kind"] and a["speaker"] == b["speaker"] and a["text"] == b["text"]
        for a, b in zip(norm, orig_recs)
    )
    print(f"回放校验：{len(norm)} 段 vs 原书 {len(orig_recs)} 段  {'逐条一致 ✓' if same else '不一致 ✗'}")
    if not same:
        for i, (a, b) in enumerate(zip(norm, orig_recs)):
            if (a["kind"], a["speaker"], a["text"]) != (b["kind"], b["speaker"], b["text"]):
                print(f"  首处差异 #{i}\n   replay={a}\n   book  ={b}")
                break

    # --- 2. 剧本表 --------------------------------------------------------
    scr_path = next((p for p in SRC.rglob("scr.ks")), None)
    rows = parse_scr(read(scr_path)) if scr_path else []
    declared = [f for r in rows for f in r["files"]]
    print(f"scr.ks：{len(rows)} 个「幕・场」，声明 {len(declared)} 个 .ks")
    dup = [f for f, n in collections.Counter(declared).items() if n > 1]
    if dup:
        print(f"  被声明多次的脚本：{dup}")

    used = {Path(n).name: n for n in story}
    missing = [f for f in declared if f not in used]
    extra = sorted(n for f, n in used.items() if f not in set(declared))
    print(f"  声明但未解到：{missing}")
    print(f"  解到但未声明（{len(extra)} 个）：{[Path(n).name for n in extra]}")

    # --- 3. 每个文件的场景名（地点＋时段）与段数 --------------------------
    info = {}
    for name in sorted(story):
        info[Path(name).name] = {
            "path": name,
            "label": scene_label(story[name][0]),
            "n": len(per_file[name]),
            "chars": sum(len(r["text"]) for r in per_file[name]),
        }
    print(f"\n{'文件':<20} {'段':>6} {'字':>8}  场景（首行注释）")
    for name in sorted(story):
        i = info[Path(name).name]
        print(f"  {Path(name).name:<18} {i['n']:>6} {i['chars']:>8}  {i['label']}")

    print(f"\n回放一致={same}  声明 {len(declared)} 个脚本 / 解到 {len(story)} 个")
    # 结论不进仓库：本任务的产出白名单只有 struct_loop.json（Raging Loop），
    # Swan Song 的表格写进 data/剧情结构_SwanSong.md，生成器每次从解包目录现算。
    return 0 if same else 1


if __name__ == "__main__":
    raise SystemExit(main())
