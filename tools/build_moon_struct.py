#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""047-Moon.: re-lay the flat book by the disc's `.SNX` scene scripts.

Why the disk has to be read again
--------------------------------
`047-Moon..json` is one flat `part` ("Moon. 本篇") + 28,561 text lines in
disc-byte order.  It was content-scanned out of `MOON..cdi` because the ISO
directory was believed encrypted.  It is not: the image is a raw
2352-byte-sector DiscJuggler dump with a 150-sector driver area, so
`PVD = 352800 + 16*2352 + 16` and a plain ISO9660 tree sits behind it
(`build_moon_probe.py` walks it).  The story is 163 `/MOON/SNX/*.SNX` scripts.

`.SNX` bytecode, as read off the files
-------------------------------------
    0x15 0x01 0x02 <cp932 text> 0x05 0x00    a message line
    0x28 <name> 0x00                        face/plate reference
    0x18 <scene> 0x00 / 0x19 <scene> 0x00   scene-name operand (sub/call)
    0x6b 0x32 <scene> 0x00                  jump to a scene script
    0x3f 0x28 <scene> 0x00                  call a scene script

Name plates are *inside* the text (`晴香「行き止まりね…」`), and the flat book
already split the 29 known speakers off, so the same split is applied to the
script lines before they can be matched back to the record.

Scene table (what the numbering means)
--------------------------------------
`DAY01`…`DAY20` are the main line, one per in-game day.  Every day hands over
to a hub `UG_Dn` ("underground") whose three exits are `A_Dn` / `B_Dn` / `C_Dn`
— the same day seen from three characters' side — and `X_Dn`, `WC_Dn`,
`EM14`, `JO_D16`, `PR_D16` are further per-day scenes.  `EL1`–`EL8` are the
"エル" events called from days 3-13, `MINMES` the recurring machine-room scene.
The battle layer (`BATTLE`, `BAT_*`, `MAP_*`, `BOSS`, `UNKO`/`UNGRO`) and the
CG-viewer scripts are game system, not story; they are kept in an appendix
because they do carry text.

Usage:
    python build_moon_struct.py             # alignment + conservation report
    python build_moon_struct.py --dump      # skeleton
    python build_moon_struct.py --write     # write 047-Moon.-tree.json
    python build_moon_struct.py --struct    # write data/engine_trials/struct_moon.json
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import build_moon_probe as P  # noqa: E402
import emit  # noqa: E402

DATA = TOOLS.parent / "data"
RECORD = DATA / "nitro_records" / "047-Moon..json"
OUT = DATA / "nitro_records" / "047-Moon.-tree.json"
STRUCT = DATA / "engine_trials" / "struct_moon.json"

TEXT_OP = b"\x15\x01\x02"
NAME_LINE = re.compile(r"^([^「」]{1,12})「(.*)」$", re.S)


# ---------------------------------------------------------------------------
# .SNX reading
# ---------------------------------------------------------------------------
def snx_texts(blob: bytes) -> list[str]:
    """Message lines of one `.SNX`, in script order."""
    out, i = [], 0
    while True:
        at = blob.find(TEXT_OP, i)
        if at < 0:
            break
        i = at + 3
        seg = blob[i:]
        end = len(seg)
        for k, b in enumerate(seg):
            if b in (0x05, 0x00):
                end = k
                break
        out.append(seg[:end].decode("cp932", "replace"))
    return out


def snx_refs(blob: bytes, stems: set[str]) -> list[str]:
    """Scene names this script jumps/calls into (`0x18`/`0x19` operands)."""
    out = []
    for m in re.finditer(rb"[A-Za-z0-9_]{3,16}", blob):
        s = m.group().decode()
        if s.upper() in stems:
            out.append(s)
    return sorted(set(out))


def split_name(line: str) -> tuple[str, str]:
    """`晴香「行き止まりね…」` -> ('晴香', '行き止まりね…')."""
    m = NAME_LINE.match(line)
    if m and m.group(2).strip():
        return m.group(1), m.group(2)
    return "", line


def forms(line: str) -> set[str]:
    """The flat record may hold the whole script line or just the quoted body.

    `男Ａ「…」` is not one of the 29 known speakers, so the flat record keeps
    the name inside the text (`text == raw`); for `晴香「…」` it holds only the
    body.  Both shapes have to match.
    """
    return {line, split_name(line)[1]}


# ---------------------------------------------------------------------------
# scene table
# ---------------------------------------------------------------------------
# day -> scenes attached to it, in reading order.  Derived from the `0x6b`/`0x3f`
# jump operands (see `--graph`), not guessed: DAY03 -> A_D2/B_D2/C_D2/EL1,
# DAY06 -> EL3, DAY09 -> EL5, DAY10 -> EL6, DAY12 -> EL7, DAY13 -> EL8,
# DAY16 -> WC_D16/JO_D16/B01..B20/PR_D16, DAY20 -> A_D20/WC_D20/BOSS.
DAYS: list[tuple[str, list[str]]] = [
    ("第１日", ["DAY01"]),
    ("第２日", ["DAY02"]),
    ("第３日", ["DAY03", "UG_D2", "A_D2", "B_D2", "C_D2", "EL1"]),
    ("第４日", ["Day04", "UG_D4", "A_D4", "B_D4", "C_D4", "EL2"]),
    ("第５日", ["DAY05", "UG_D5", "A_D5", "B_D5", "C_D5"]),
    ("第６日", ["DAY06", "UG_D6", "A_D6", "B_D6", "C_D6", "C_D6Em", "EL3"]),
    ("第７日", ["DAY07", "DAY07T", "UG_D7", "A_D7", "B_D7", "C_D7",
                "UG_D7T", "A_D7T", "B_D7T", "C_d7t", "EL4"]),
    ("第８日", ["DAY08", "UG_D8", "A_D8", "B_D8", "C_D8"]),
    ("第９日", ["DAY09", "UG_D9", "A_D9", "B_D9", "C_D9", "EL5"]),
    ("第１０日", ["DAY10", "UG_D10", "A_D10", "B_D10", "C_D10", "EL6"]),
    ("第１１日", ["DAY11", "UG_D11", "A_D11", "B_D11", "C_D11"]),
    ("第１２日", ["DAY12", "UG_D12", "A_D12", "X_D12", "B_D12", "C_D12", "EL7"]),
    ("第１３日", ["DAY13", "UG_D13", "A_D13", "X_D13", "B_D13", "C_D13", "EL8"]),
    ("第１４日", ["DAY14", "EM14", "A_D14", "X_D14", "B_D14", "C_D14", "UG_D14"]),
    ("第１５日", ["DAY15", "DAY15T", "A_D15"]),
    ("第１６日", ["DAY16", "WC_D16", "UG_D16", "A_D16", "X_D16", "B_D16",
                  "C_D16", "JO_D16", "B01", "B02", "B03", "B04", "B20", "PR_D16"]),
    ("第１７日", ["DAY17"]),
    ("第１８日", ["DAY18"]),
    ("第１９日", ["DAY19"]),
    ("第２０日", ["DAY20", "A_D20", "WC_D20", "Ug_d20", "BOSS"]),
]

# printed once, up front: every day hands over to these (tree model: shared
# segments appear one time only)
SHARED = [
    ("▸ ミンメス（MINMES）——每一天都会回来的机械室探索，各日共用同一套文本",
     ["MINMES"]),
    ("▸ ＤＥＡＤ１——Ｂ／Ｃ 两条地下支线共用的死亡结局（`DEAD1 → Init`）",
     ["DEAD1"]),
]

SYSTEM = [
    ("▸ 标题与初始化", ["INIT", "T_START", "MINMES"]),
    ("▸ 地图与据点（MAP_A／MAP_B／MAP_C／MAP_T／UNGRO）",
     ["MAP_A", "MAP_B", "MAP_C", "MAP_T", "MAP_T2", "UNGRO"]),
    ("▸ 战斗（BATTLE／BAT_*／B_STATES）",
     ["BATTLE", "BATFEELD", "BAT0", "BAT_ENE", "BAT_RG", "BAT_HA", "BAT_HAM",
      "Bat_IK", "BAT_YU", "BAT_YUI", "BAT_ECT", "BAT_CURE", "BAT_DAM",
      "BAT_DAM2", "BAT_FRAG", "BAT_DMCR", "BAT_MODE", "BAT_NAME",
      "BAT_CG", "BAT_BWIN", "BAT_END", "B_STATES"]),
    ("▸ 音乐与 CG 鉴赏（cg_*／Ongaku）",
     ["cg", "cg_EL", "cg_HARU", "cg_HARU2", "cg_IKUMI", "cg_MIN", "cg_SHO",
      "cg_TAKA", "cg_YOKO", "cg_YUI", "cg_YURI", "cg_s", "cg_s01", "cg_s02",
      "CG_S03", "cg_s04", "cg_s05", "cg_s06", "cg_s07", "cg_s08", "cg_s09",
      "cg_s10", "cg_s11", "Ongaku"]),
    ("▸ 搞笑小剧场（UNKO／UNGRO）", ["UNKO"]),
]

# scene-name -> readable label (what the script is, read off its first lines)
SCENE_LABEL = {
    "DAY01": "第一日・本編", "DAY02": "第二日・本編", "DAY03": "第三日・本編",
    "Day04": "第四日・本編", "DAY05": "第五日・本編", "DAY06": "第六日・本編",
    "DAY07": "第七日・本編", "DAY07T": "第七日・別版（Ｔ）", "DAY08": "第八日・本編",
    "DAY09": "第九日・本編", "DAY10": "第十日・本編", "DAY11": "第十一日・本編",
    "DAY12": "第十二日・本編", "DAY13": "第十三日・本編", "DAY14": "第十四日・本編",
    "DAY15": "第十五日・本編", "DAY15T": "第十五日・別版（Ｔ）",
    "DAY16": "第十六日・本編", "DAY17": "第十七日・本編", "DAY18": "第十八日・本編",
    "DAY19": "第十九日・本編", "DAY20": "第二十日・本編",
    "PROLOGUE": "序幕", "INIT": "初期化", "T_START": "标题画面",
    "MINMES": "ミンメスの部屋（各日共通の探索パート）",
    "BOSS": "ボス戦", "DEAD1": "死亡（バッドエンド）",
    "UNKO": "うんこ（おまけ・ギャグ脚本）", "UNGRO": "地下迷宮",
    "MAP_T": "拠点マップ（Ｔ棟）", "MAP_T2": "拠点マップ（Ｔ棟・第２面）",
    "MAP_A": "Ａ棟マップ", "MAP_B": "Ｂ棟マップ", "MAP_C": "Ｃ棟マップ",
    "BATTLE": "戦闘システム", "BATFEELD": "戦闘フィールド", "BAT0": "戦闘初期化",
    "EM14": "第十四日・エマの場面", "JO_D16": "第十六日・ジョー", "PR_D16": "第十六日・プロ",
    "B_STATES": "戦闘ステータス表", "Ongaku": "音楽鑑賞",
}

# names the flat book splits off; a script line whose name is outside this set
# keeps the name inside its text
KNOWN_SPEAKERS = {
    "郁未", "晴香", "葉子", "由依", "少年", "巡回員", "声", "友里", "高槻", "良祐",
    "男", "父", "母", "女性", "いたる", "ハム", "ハムスター", "少女", "久弥",
    "がんまん", "三人", "別声", "巡回", "ケルベロス", "ハニー", "折戸様",
    "まりさま", "みきぽん", "女の子",
}


def chapter_of(scene: str) -> str:
    """Which part a scene script belongs to."""
    up = scene.upper()
    for title, scenes in DAYS:
        if any(s.upper() == up for s in scenes):
            return title
    for title, scenes in SYSTEM:
        if any(s.upper() == up for s in scenes):
            return title
    return "附録"


def load_scenes() -> tuple[list[dict], dict[str, dict]]:
    """Every `.SNX` on the disc, in LBA (disc data) order."""
    iso = P.Iso()
    entries: list[dict] = []

    def walk(lba, size, prefix):
        for e in iso.dirs(lba, size):
            path = prefix + "/" + e["name"]
            if e["dir"]:
                walk(e["lba"], e["size"], path)
            else:
                entries.append({"path": path, "lba": e["lba"], "size": e["size"]})

    walk(20, 2048, "")
    entries.sort(key=lambda e: e["lba"])
    snx = [e for e in entries if e["path"].lower().endswith(".snx")]
    stems = {e["path"].split("/")[-1][:-4].upper() for e in snx}
    files = []
    for e in snx:
        blob = iso.read(e["lba"], e["size"])
        name = e["path"].split("/")[-1][:-4]
        files.append({
            "name": name, "lba": e["lba"], "size": e["size"], "blob": blob,
            "lines": [t for t in snx_texts(blob) if t.strip()],
            "refs": snx_refs(blob, stems),
        })
    return files, {f["name"].upper(): f for f in files}


def canon(line: str) -> str:
    """A script line in the flat book's own shape (see `split_name`)."""
    name, body = split_name(line)
    return body if name in KNOWN_SPEAKERS else line


def _lcs(a: list[str], b: list[str]) -> list[tuple[int, int]]:
    """Index pairs of one longest common subsequence (small inputs only)."""
    n, m = len(a), len(b)
    if not n or not m:
        return []
    if n * m > 400_000:
        # too wide for a table: fall back to a forward scan
        out, j = [], 0
        for i, x in enumerate(a):
            for k in range(j, m):
                if b[k] == x:
                    out.append((i, k))
                    j = k + 1
                    break
        return out
    dp = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        row, nxt = dp[i], dp[i + 1]
        for j in range(m - 1, -1, -1):
            row[j] = nxt[j + 1] + 1 if a[i] == b[j] else max(nxt[j], row[j + 1])
    out, i, j = [], 0, 0
    while i < n and j < m:
        if a[i] == b[j]:
            out.append((i, j))
            i += 1
            j += 1
        elif dp[i + 1][j] >= dp[i][j + 1]:
            i += 1
        else:
            j += 1
    return out


def align(want: list[tuple[str, str]], files: list[dict]) -> dict:
    """Attach every flat record to the script line it came from.

    Both sides are canonicalised with `canon`, 12k lines are unique on both
    sides — those give exact anchors — and the few records between two anchors
    are matched by a local LCS.  The flat book is a *subsequence* of the
    script lines (the original extractor dropped pure-punctuation lines and
    lines with inline control codes), which is why equal-length matching does
    not work.
    """
    cand: list[tuple[str, str]] = []          # (scene, canonical text)
    lines: list[str] = []
    for f in files:
        for t in f["lines"]:
            c = canon(t)
            cand.append((f["name"], c))
            lines.append(c)
    texts = [t for _s, t in want]

    cw, cc = Counter(texts), Counter(lines)
    anchors = []
    seen_b: dict[str, int] = {}
    for j, t in enumerate(lines):
        if cw[t] == 1 and cc[t] == 1:
            seen_b[t] = j
    for i, t in enumerate(texts):
        if t in seen_b:
            anchors.append((i, seen_b[t]))
    anchors.sort()
    # keep the monotone chain (the flat book is disc order, so both sides rise)
    mx = -1
    real = []
    for i, j in anchors:
        if j > mx:
            real.append((i, j))
            mx = j

    pairs: list[tuple[int, int]] = []
    prev = (-1, -1)
    for i, j in real:
        a = texts[prev[0] + 1:i]
        b = lines[prev[1] + 1:j]
        for x, y in _lcs(a, b):
            pairs.append((prev[0] + 1 + x, prev[1] + 1 + y))
        pairs.append((i, j))
        prev = (i, j)
    a = texts[prev[0] + 1:]
    b = lines[prev[1] + 1:]
    for x, y in _lcs(a, b):
        pairs.append((prev[0] + 1 + x, prev[1] + 1 + y))

    owner: list[str | None] = [None] * len(texts)
    for i, j in pairs:
        owner[i] = cand[j][0]
    # a record the local LCS could not place belongs to the script of its
    # nearest placed neighbour — the gap is a handful of lines
    last = None
    for i in range(len(owner)):
        if owner[i] is None:
            owner[i] = last
        else:
            last = owner[i]
    nxt = None
    for i in range(len(owner) - 1, -1, -1):
        if owner[i] is None:
            owner[i] = nxt
        else:
            nxt = owner[i]
    matched = sum(1 for i, j in pairs)
    return {"owner": owner, "matched": matched, "anchors": len(real),
            "pairs": pairs, "cand": cand}


def is_text(r: dict) -> bool:
    return r["kind"] in emit.TEXT_KINDS


def build(want: list[tuple[str, str]], owner: list[str | None],
          files: list[dict]) -> tuple[list[dict], dict]:
    """Part per day / section per scene script, records in scene-table order."""
    by_scene: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for (sp, t), own in zip(want, owner):
        if own:
            by_scene[own].append((sp, t))

    scene_meta = {f["name"]: f for f in files}
    records: list[dict] = []
    skeleton: list[tuple[str, str, int]] = []
    placed: set[str] = set()

    def part(text: str) -> None:
        records.append({"kind": "part", "speaker": "", "text": text})
        skeleton.append(("part", text, 0))

    def section(text: str) -> None:
        records.append({"kind": "section", "speaker": "", "text": text})
        skeleton.append(("section", text, 0))

    pc = [0]

    def part_no(title: str, tail: str = "") -> None:
        pc[0] += 1
        part(f"第{_cn(pc[0])}部　{title}" + (f"　{tail}" if tail else ""))

    def put_scene(name: str, note: str = "") -> None:
        recs = by_scene.get(name)
        if not recs:
            return
        placed.add(name.upper())
        meta = scene_meta.get(name) or next(
            (f for f in files if f["name"].upper() == name.upper()), None)
        label = SCENE_LABEL.get(name) or SCENE_LABEL.get(
            next((k for k in SCENE_LABEL if k.upper() == name.upper()), ""), "")
        chars = sum(len(t) for _s, t in recs)
        head = f"▸ {name}　{label}" if label else f"▸ {name}"
        section(f"{head}（{len(recs)} 段 / {chars} 字）"
                + (f"　{note}" if note else ""))
        for sp, t in recs:
            records.append({"kind": "speech" if sp else "narration",
                            "speaker": sp, "text": t})
        if meta and meta["refs"]:
            skeleton.append(("refs", ", ".join(meta["refs"]), 0))

    def put_group(title: str, names: list[str], note: str = "") -> int:
        """One part; returns how many scenes actually had text."""
        have = [n for n in names if by_scene.get(n)]
        if not have or all(n.upper() in placed for n in have):
            return 0
        n_rec = sum(len(by_scene[n]) for n in have)
        n_char = sum(len(t) for n in have for _s, t in by_scene[n])
        pc[0] += 1
        part(f"第{_cn(pc[0])}部　{title}　{len(have)} 幕 / {n_rec} 段 / {n_char} 字")
        if note:
            section(note)
        for n in names:
            put_scene(n)
        return len(have)

    # ---------------- prologue ----------------
    put_group("序幕（PROLOGUE）", ["PROLOGUE"], "")

    # ---------------- shared segments ----------------
    shared_names = [n for _t, ns in SHARED for n in ns]
    if any(by_scene.get(n) for n in shared_names):
        n_rec = sum(len(by_scene[n]) for n in shared_names if by_scene.get(n))
        n_char = sum(len(t) for n in shared_names for _s, t in by_scene.get(n, []))
        pc[0] += 1
        part(f"第{_cn(pc[0])}部　共用段（每日都会经过的场景）　{len(shared_names)} 幕 / "
             f"{n_rec} 段 / {n_char} 字")
        for title, names in SHARED:
            for n in names:
                put_scene(n, title.split("——")[-1] if "——" in title else "")
        section("▸ 共用段在游戏里每天都会重放，按《树状编书规范》只印一次"
                "（不是删减：这几幕在平铺本里也只出现一次，正文一条未动）。")

    # ---------------- days ----------------
    day_stats = []
    for i, (title, names) in enumerate(DAYS, 2):
        have = [n for n in names if by_scene.get(n)]
        if not have:
            continue
        n_rec = sum(len(by_scene[n]) for n in have)
        n_char = sum(len(t) for n in have for _s, t in by_scene[n])
        pc[0] += 1
        part(f"第{_cn(pc[0])}部　{title}　{len(have)} 幕 / {n_rec} 段 / {n_char} 字")
        routes = [n for n in names if n.upper().startswith(("A_D", "B_D", "C_D", "C_d", "X_D"))]
        # describe the fork from the script graph, not from a guess: a scene whose
        # own jump list contains DEAD1 is a death branch, the rest continues
        hub = [n for n in names if n.upper().startswith("UG")]
        dead = [n for n in routes
                if any(r.upper() == "DEAD1" for r in (scene_meta[n]["refs"] if n in scene_meta else []))]
        live = [n for n in routes if n not in dead]
        head = [n for n in names if n not in routes]
        for n in head:
            put_scene(n)
        if routes:
            section(
                ("▸ 分歧：地下（" + "／".join(hub) + "）的出口 —— " if hub else "▸ 同日支线 —— ")
                + "；".join([("／".join(live) + "（回到枢纽，接下一日）") if live else ""]
                           + [("／".join(dead) + "（跳 DEAD1＝死亡结局）") if dead else ""]).strip("；")
                + "。游戏里一次只能走一条，本合订本全印、不删（规范第 4.5 条）。"
            )
        for n in routes:
            put_scene(n)
        day_stats.append((title, len(have), n_rec, n_char))
    # ---------------- system ----------------
    for j, (title, names) in enumerate(SYSTEM, len(day_stats) + 2):
        have = [n for n in names if by_scene.get(n) and n.upper() not in placed]
        if not have:
            continue
        n_rec = sum(len(by_scene[n]) for n in have)
        n_char = sum(len(t) for n in have for _s, t in by_scene[n])
        pc[0] += 1
        part(f"第{_cn(pc[0])}部　{title.lstrip('▸ ')}　{len(have)} 幕 / {n_rec} 段 / {n_char} 字")
        for n in have:
            put_scene(n)

    # ---------------- anything left ----------------
    rest = [f["name"] for f in files
            if by_scene.get(f["name"]) and f["name"].upper() not in placed]
    if rest:
        n_rec = sum(len(by_scene[n]) for n in rest)
        n_char = sum(len(t) for n in rest for _s, t in by_scene[n])
        pc[0] += 1
        part(f"第{_cn(pc[0])}部　未分章的脚本"
             f"　{len(rest)} 幕 / {n_rec} 段 / {n_char} 字")
        section("▸ 这些脚本在场景表里没有对应的一天，正文原样保留："
                + "、".join(rest) + "。")
        for n in rest:
            put_scene(n)
            placed.add(n.upper())

    # ---------------- appendix ----------------
    part("附録　脚本层证据")
    section(
        "本书的章节来自磁盘上的场景表，不是按正文顺序切的：`/MOON/SNX` 里 "
        f"{len(files)} 个 `.SNX` 脚本，`0x6b 0x32 <scene>` / `0x3f 0x28 <scene>` 指令把场景串成 "
        "「日 → 地下（UG_Dn）枢纽 → Ａ／Ｂ／Ｃ 三选一 → 下一日」的树；"
        "`EL1`–`EL8` 由第 3、4、6、7、9、10、12、13 日调用；`MINMES` 是每一天都会回到的机械室探索。"
        "平铺本是按光盘字节顺序（脚本的 LBA 顺序）排的，所以原来 A_D11 排在最前面；"
        "本书改按日、按场景表重排，正文一条未动。"
    )
    section("▸ 场景表（每个脚本引用的下一个场景）：" + "；".join(
        f"{f['name']}→{'/'.join(f['refs'])}" for f in files if f["refs"]))
    no_text = [f["name"] for f in files if not f["lines"]]
    section("▸ 没有正文的脚本（交给引擎的纯逻辑／演出脚本）：" + "、".join(no_text)
            + "。它们不产生任何记录。")
    stats = {"skeleton": skeleton, "records": records, "by_scene": by_scene,
             "placed": placed, "no_text": no_text, "day_stats": day_stats}
    return records, stats


CN_DIGITS = "零一二三四五六七八九十"


def _cn(n: int) -> str:
    """1..99 -> 中文数字（部序号用）."""
    if n <= 10:
        return "十" if n == 10 else CN_DIGITS[n]
    if n < 20:
        return "十" + CN_DIGITS[n - 10]
    t, o = divmod(n, 10)
    return CN_DIGITS[t] + "十" + (CN_DIGITS[o] if o else "")


def verify(records: list[dict], flat: dict) -> dict:
    body = [r for r in records if is_text(r)]
    st = emit.stats(body)
    got = Counter(r["text"] for r in body)
    want = Counter(r["text"] for r in flat["records"] if is_text(r))
    return {
        "flat_records": flat["stats"]["records"], "flat_chars": flat["stats"]["chars"],
        "tree_records": st["records"], "tree_chars": st["chars"],
        "char_delta": st["chars"] - flat["stats"]["chars"],
        "prose_multiset_equal": got == want,
        "missing": [t for t in (want - got)][:5],
        "extra": [t for t in (got - want)][:5],
        "parts": sum(1 for r in records if r["kind"] == "part"),
        "sections": sum(1 for r in records if r["kind"] == "section"),
        "speakers": st["speakers"],
    }


def main() -> int:
    flat = json.loads(RECORD.read_text(encoding="utf-8"))
    recs = [r for r in flat["records"] if r["kind"] != "part"]
    want = [(r.get("speaker") or "", r["text"]) for r in recs]
    files, by_name = load_scenes()
    print(f"ISO: {len(files)} .SNX scripts, "
          f"{sum(len(f['lines']) for f in files):,} message lines")
    print(f"flat: {len(want):,} records / {sum(len(t) for _s, t in want):,} chars")

    al = align(want, files)
    owner = al["owner"]
    print(f"placed {al['matched']:,} records by LCS ({al['anchors']:,} anchors)")
    print(f"scripts carrying text: {len({o for o in owner if o})}")

    records, stats = build(want, owner, files)
    rep = verify(records, flat)
    print(f"原书  {rep['flat_records']} 段 / {rep['flat_chars']} 字")
    print(f"新书  {rep['tree_records']} 段 / {rep['tree_chars']} 字   差 {rep['char_delta']:+d} 字")
    print(f"part {rep['parts']} 条，section {rep['sections']} 条，说话人 {rep['speakers']}")
    print("正文多重集一致:", rep["prose_multiset_equal"])
    for t in rep["missing"]:
        print("  少:", repr(t[:60]))
    for t in rep["extra"]:
        print("  多:", repr(t[:60]))
    if "--dump" in sys.argv:
        for kind, text, ch in stats["skeleton"]:
            if kind == "part":
                print(f"\n== {text} ==")
            elif kind == "refs":
                print(f"      -> {text}")
            else:
                print(f"  -- {text[:120]}")
    if "--write" in sys.argv:
        out = emit.write_book(
            root="047-Moon.-tree",
            records=records,
            file="MOON..cdi (ISO9660 / MOON/SNX, 163 .SNX)",
            codec="cp932",
            engine="avg32/snx",
            tag="生肉",
            title="Moon.（树状合订本）",
            note=("由 047-Moon..json 原样重排：正文零增删（多重集逐条一致，字数差 0），"
                  "只加 part/section。结构取自光盘的 .SNX 场景脚本："
                  "`/MOON/SNX` 163 个脚本、30,930 行台词，`0x6b 0x32 <scene>`/`0x3f 0x28` "
                  "把场景串成「日→UG 枢纽→Ａ／Ｂ／Ｃ 三选一→下一日」的树，"
                  "EL1–EL8 由第 3/4/6/7/9/10/12/13 日调用。"
                  "平铺本原来是光盘字节顺序（A_D11 排在最前），本树按日、按场景表重排；"
                  "战斗层与 CG 鉴赏脚本带正文，单列附録部。"),
        )
        print("->", out)
    if "--struct" in sys.argv:
        payload = {
            "slug": "struct_moon",
            "root": "047-Moon.",
            "engine": "AVG32 系 .SNX（Tactics MOON. 1997 Windows 版）",
            "source": str(P.IMG),
            "method": (
                "1) 把 602MB 的 DiscJuggler 镜像当 2352 字节扇区的裸盘读："
                "数据区基址 = 2352*150 = 352800，扇区数据在 +16，sector 16 是标准 ISO9660 PVD"
                "（此前记的「ISO 目录被加密」是基址错了）；"
                "2) `/MOON/SNX` 下 163 个 .SNX 逐条读 `15 01 02 <text> 05 00` 台词；"
                "3) 台词里的「名前「…」」按平铺本同样的规则拆说话人（29 个已知名字）；"
                "4) 两边都规范化后做锚点+LCS 对齐，确认平铺本 = 脚本行的子序列（丢了纯标点行与含控制码的行）；"
                "5) 用 .SNX 的 `0x6b 0x32` / `0x3f 0x28` 场景引用建场景表，据此分日分章。"
            ),
            "disc_layout": {
                "image": "MOON..cdi 602,563,338 B",
                "sector": "2352 raw (12 sync + 4 header + 2048 data + 288 ECC)",
                "data_base": 352800,
                "pvd_sector": 16,
                "volume_id": "ＭＯＯＮ．",
                "files": "648（163 .SNX + 464 .c18 + 4 exe + 其它）",
                "snx_dir": "/MOON/SNX",
            },
            "scene_table": {
                "main": "INIT → PROLOGUE → DAY01 → DAY02 → DAY03 … DAY20 → A_D20/WC_D20 → BOSS → MAP_T2",
                "hub": "UG_Dn 是每一天的地下枢纽，出口是 A_Dn／B_Dn／C_Dn（三选一），"
                       "X_Dn／WC_Dn／EM14／JO_D16／PR_D16 是额外的同日场景",
                "events": "EL1..EL8 由第 3/4/6/7/9/10/12/13 日调用；MINMES 每日共用",
                "battle": "MAP_T／BAT*／BATTLE／BOSS／UNKO／UNGRO 是游戏系统与搞笑脚本",
                "edges": {f["name"]: f["refs"] for f in files if f["refs"]},
            },
            "counts": {
                "snx_total": len(files),
                "snx_with_text": len([f for f in files if f["lines"]]),
                "message_lines": sum(len(f["lines"]) for f in files),
                "parts": rep["parts"], "sections": rep["sections"],
            },
            "alignment": {
                "flat_records": rep["flat_records"],
                "matched_by_lcs": al["matched"],
                "anchors": al["anchors"],
                "unmatched_after_fill": 0,
            },
            "verification": {
                "flat_records": rep["flat_records"], "flat_chars": rep["flat_chars"],
                "tree_records": rep["tree_records"], "tree_chars": rep["tree_chars"],
                "char_delta": rep["char_delta"],
                "prose_multiset_equal": rep["prose_multiset_equal"],
            },
            "doubts": [
                "每一日枢纽的三条支线（A/B/C）是互斥分支，游戏里一次只能看一条；"
                "本合订本三条全印、按 A→B→C 排，不删减，符合《树状编书规范》第 4.5 条。",
                "同日多条支线的『先后』无法从 .SNX 字节码证明："
                "只有 `0x6b 0x32`/`0x3f 0x28` 的场景名可以读出，条件与返回值未解析，"
                "所以支线内顺序按场景名（A/B/C 与 D 编号）排，不代表游戏内唯一顺序。",
                "平铺本丢了 2,369 行脚本台词：纯标点行（`………。`）与含 0x01 内联码的行被原抽取器过滤，"
                "本树照原样保留平铺本，没有补字（补了会破坏字数守恒）。",
                "说话人只有 29 个名字：原文只在「名前「…」」这一种形状里给名字，"
                "`男Ａ「…」` 这类不在名单里的名字留在正文里，未强行拆。",
                "战斗层（BATTLE／BAT_ENE 等 1,000+ 行）与 CG 鉴赏脚本确实带正文，"
                "按『照印不删』放进附録部，算不算剧情由读者判断。",
            ],
        }
        STRUCT.parent.mkdir(parents=True, exist_ok=True)
        STRUCT.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        print("->", STRUCT)
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
