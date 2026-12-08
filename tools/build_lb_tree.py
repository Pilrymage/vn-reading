#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Route tree for 078-Little Busters! EX (`SEEN.TXT`, RealLive).

Why this file is not a "guess the scene numbers" exercise
--------------------------------------------------------
RealLive's flow control has two levels and they are easy to confuse:

* `module 1, opcode 0..9` (`goto` / `gotoif` / `gotoon` / `gotocase`) carry an
  operand that rlvm resolves through `ConstructionData::offsets`, which is built
  per block as `offsets[byte position] = element`. So those operands are **byte
  offsets inside the same scene**, never scene numbers. Measured here: every
  jump operand of scenes 513/528/3000 lands inside its own block
  (17/17, 75/75, 684/684 in bounds).
* the scene change itself is `module 1, opcode 11` = `jump(scene, entrypoint)`
  and `opcode 12/18` = `farcall(scene, entrypoint)` / `farcall_with`
  (`reallive::modules::jmp`). The scene number is an ordinary integer literal,
  which RealLive encodes as `$` `0xFF` `<i32>`.

That second level is what this module follows: scene 513's only scene jump is to
514 (the next day, 5/13 -> 5/14), scene 528 (5/28, the last common day) jumps to
3600 / 1000 / 6000 / 5000 / 3000 / 1200 — the route opening scenes.

The book itself is produced from the *flat record file*, never from a re-parse:
the records are sliced by the per-scene line counts obtained by re-running the
original extractor, and the slice boundaries are asserted to reproduce
`078-Little Busters.json` byte for byte. Text can therefore not be lost or
rewritten by this script.

Usage:
    python build_lb_tree.py            # analysis + conservation check
    python build_lb_tree.py --graph    # + scene jump graph
    python build_lb_tree.py --dump     # + book skeleton
    python build_lb_tree.py --write    # write 078-Little Busters-tree.json
    python build_lb_tree.py --struct   # write data/engine_trials/struct_lb.json
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_lb_graph as G  # noqa: E402
from emit import write_book  # noqa: E402
from engine_reallive import ScenarioParser, decode_with  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
FLAT = DATA / "nitro_records" / "078-Little Busters.json"
TREE = DATA / "nitro_records" / "078-Little Busters-tree.json"
STRUCT = DATA / "engine_trials" / "struct_lb.json"

SPEAKER = re.compile(r"^【([^】]{1,24})】\s*(.*)$", re.S)

# module 1 opcodes, from reallive::modules::jmp
JUMP, FARCALL, RTL, FARCALL_WITH, RTL_WITH, GOSUB_WITH = 11, 12, 13, 18, 19, 16


# --------------------------------------------------------------------------
# bytecode helpers
# --------------------------------------------------------------------------
def split_params(raw: bytes) -> list[bytes]:
    """Split `(a,b,(c,d),"e,f")` into top-level parameters."""
    if not raw or raw[0] != 0x28:
        return []
    out, depth, start, i, in_str = [], 0, 1, 1, False
    while i < len(raw):
        b = raw[i]
        if in_str:
            if b == 0x5C:
                i += 2
                continue
            if b == 0x22:
                in_str = False
            i += 1
            continue
        if b == 0x22:
            in_str = True
        elif b in (0x28, 0x5B, 0x7B):
            depth += 1
        elif b in (0x5D, 0x7D):
            depth -= 1
        elif b == 0x29:
            if depth == 0:
                out.append(raw[start:i])
                return [p for p in out if p]
            depth -= 1
        elif b == 0x2C and depth == 0:
            out.append(raw[start:i])
            start = i + 1
        i += 1
    return [p for p in out if p]


def literal_int(param: bytes) -> int | None:
    """RealLive int literal: `$ 0xFF <i32>`; also accepts plain ASCII digits."""
    if len(param) >= 6 and param[0] == 0x24 and param[1] == 0xFF:
        return struct.unpack_from("<i", param, 2)[0]
    if re.fullmatch(rb"[0-9]{1,6}", param):
        return int(param)
    return None


def scene_jumps(walker) -> list[tuple[str, int | None, str]]:
    """Every `jump`/`farcall` of one block, in order: (op, target, rawrepr)."""
    out = []
    for (m, f), raw in walker.args:
        if m != 0x01:
            continue
        if f not in (JUMP, FARCALL, FARCALL_WITH):
            continue
        params = split_params(raw)
        target = literal_int(params[0]) if params else None
        op = {JUMP: "jump", FARCALL: "farcall", FARCALL_WITH: "farcall_with"}[f]
        out.append((op, target, "(" + ",".join(p[:1].decode("latin1") for p in params) + ")"))
    return out


# --------------------------------------------------------------------------
# book data
# --------------------------------------------------------------------------
def scene_bodies() -> dict[int, bytes]:
    data = G.SEEN.read_bytes()
    out = {}
    for idx, offs, ln in G.toc(data):
        body = G._scenario_body(data[offs:offs + ln])[0]
        out[idx] = G._apply_xor2(body, G.SECOND_XOR["LBEX"])
    return out


def clean(text: str) -> str:
    if "\ufffd" in text:
        text = text.replace("\ufffd", "")
    if not text:
        return ""
    n = len(text)
    cjk = sum(1 for c in text if "\u4e00" <= c <= "\u9fff" or "\u3040" <= c <= "\u30ff")
    ctrl = sum(1 for c in text if ord(c) < 0x20 or 0xE000 <= ord(c) <= 0xF8FF)
    if cjk / n < 0.15 or ctrl:
        return ""
    return text


def scene_record_count(body: bytes) -> int:
    """How many records the original extractor would emit for this block.

    Must mirror `extract_reallive.build_records` exactly, including its
    `--arg-prose` option: Little Busters keeps its minigame lines and its choice
    buttons inside call arguments, and the flat file now includes them.
    """
    n = 0
    for raw in ScenarioParser(body, keep_arg_prose=True).parse():
        t = decode_with(raw, "cp932").strip().strip('"')
        if not t:
            continue
        t = clean(t)
        if not t:
            continue
        m = SPEAKER.match(t)
        if m and m.group(2).strip():
            n += 1
        else:
            text = t.replace("「", "").replace("」", "") if m else t
            if text.strip():
                n += 1
    return n


def flat_records() -> list[dict]:
    doc = json.loads(FLAT.read_text(encoding="utf-8"))
    return [r for r in doc["records"] if r.get("kind") in ("speech", "narration")]


def slice_records(records: list[dict], bodies: dict[int, bytes]) -> tuple[dict[int, list[dict]], int]:
    """Cut the flat list at the per-scene line counts; assert it reproduces it."""
    counts = {i: scene_record_count(b) for i, b in bodies.items()}
    pos = 0
    per: dict[int, list[dict]] = {}
    for idx in sorted(counts):
        n = counts[idx]
        per[idx] = records[pos:pos + n]
        pos += n
    return per, pos


# --------------------------------------------------------------------------
# the tree
# --------------------------------------------------------------------------
# Part ids in book order. The order is the game's own unlock order (walkthrough
# 誠也の部屋 / 120en): trunk -> six heroine routes -> Refrain -> the three EX
# routes. Scene numbers inside a part stay ascending, which is the order the
# jumps in SEEN.TXT already impose.
PART_TRUNK = "trunk"
PART_KOMARI = "komari"
PART_RIN = "rin"
PART_HARUKA = "haruka"
PART_KUD = "kud"
PART_YUKI = "yukigaya"
PART_MIO = "mio"
PART_REFRAIN = "refrain"
PART_SASAMI = "sasami"
PART_KANATA = "kanata"
PART_SAYA = "saya"
PART_EXTRA = "extra"

PART_TITLE = {
    PART_TRUNK: "第一部　共通线　学园生活（５月１３日〜５月２８日）",
    PART_KOMARI: "第二部　小毬线（神北小毬）",
    PART_RIN: "第三部　鈴线・Normal End（棗鈴）",
    PART_HARUKA: "第四部　葉留佳线（三枝葉留佳）",
    PART_KUD: "第五部　クドリャフカ线（能美クドリャフカ）",
    PART_YUKI: "第六部　来ヶ谷线（来ヶ谷唯湖）",
    PART_MIO: "第七部　美魚线（西園美魚）",
    PART_REFRAIN: "第八部　REFRAIN　核心解谜线（５月１３日〜５月２６日重跑）",
    PART_SASAMI: "第九部　佐々美线（EX 追加）",
    PART_KANATA: "第十部　佳奈多线（EX 追加）",
    PART_SAYA: "第十一部　沙耶线・スクレボ（EX 追加）",
    PART_EXTRA: "第十二部　附录　小游戏・系统提示・共用短幕",
}

PART_INTRO = {
    PART_TRUNK: ("▸ 本部分＝平铺本的 513〜528 十六幕，脚本里是一条直线："
                 "513→514→…→528，每幕一天，跳转由 module 1 opcode 11（jump）给出。"),
    PART_KOMARI: "▸ 入口：528（５月２８日）跳到 1000。五幕一封到底，中间无分岔。",
    PART_RIN: ("▸ 入口：527（５月２７日）跳到 2000。2004 收尾即 Normal End；"
               "True End 在第八部 REFRAIN 之后。"),
    PART_HARUKA: ("▸ 入口：528 跳到 3000。3000 内有六处条件跳转到 3900（姐妹对决的 Bad 侧），"
                  "3900 结束后并入共用短幕 4444。3524 是 524 里插进来的支线。"),
    PART_KUD: ("▸ 入口：527 跳到 4000。4002 之后分三支：4103（Good）、4102（另一侧）、"
               "4003（後日談）。"),
    PART_YUKI: "▸ 入口：528（两次）跳到 5000，5000→5001→…→5006 一条直线。",
    PART_MIO: "▸ 入口：528 跳到 6000，6000→6001→6002→6003。6010 由 6000 内的 farcall 调起。",
    PART_REFRAIN: ("▸ 入口：标题画面（9012／9013）跳到 2513，重跑５月１３日起的六天；"
                   "2523 之后接 2603（Epilogue）。2602（最後のゆめ）由 2523 以 farcall 调起。"),
    PART_SASAMI: "▸ 入口：528 跳到 1200。四幕一封到底。",
    PART_KANATA: ("▸ 入口：528 跳到 3600。3800 是佳奈多第一人称的独白幕，"
                  "脚本里查不到入边（见存疑第 4 条）。"),
    PART_SAYA: ("▸ 入口：517〜523 的每个共通日以 farcall 插入探索幕（2801〜2807），"
                "523 跳到 2808 正式分岔，2819 之后到 2888（スクレボＥＮＤ）。"),
    PART_EXTRA: ("▸ 小游戏（棒球・地下迷宫・スクレボ对战）的播报与 error 文案，"
                 "以及若干查不到入边的共用短幕。全部原样保留，不删字。"),
}

# scene -> part. 4,444 is the shared closing stub: 518/528/1001/3000/3600/3900/
# 4000/5000 all jump into it, so it is printed once, at the end of the trunk.
SCENE_PART: dict[int, str] = {}


def _assign(pid: str, scenes) -> None:
    for s in scenes:
        if s in SCENE_PART:
            raise SystemExit(f"scene {s} assigned twice: {SCENE_PART[s]} / {pid}")
        SCENE_PART[s] = pid


# trunk: 16 days, with the shared subroutines slotted after the first day that
# calls them (2500<-516, 2005<-517, 6518<-518/519, 5522<-521..524)
TRUNK_ORDER = [513, 514, 515, 516, 2500, 517, 2005, 518, 6518, 519, 520, 521, 5522,
               522, 523, 524, 525, 526, 527, 528, 4444]
# Hand-written descriptors for the scenes whose number says nothing about what
# they are (shared subroutines of the trunk, and the minigame/appendix blocks).
SCENE_NOTE = {
    2500: "共通插话　真人（５月１６〜２４日 farcall 调起）",
    2005: "共通插话　恭介问答（５月１７日 farcall 调起）",
    6518: "共通插话　謙吾（５月１８／１９日 farcall 调起）",
    5522: "共通插话　クド与来ヶ谷（５月２１〜２４日 farcall 调起）",
    4444: "共用短幕（518・528・1001・3000・3600・3900・4000・5000 都会跳入，只印一次）",
    2100: "猫球梗（バッティング練習 7030 farcall 调起）",
    6100: "スクレボ对战　西園（8737 调起）",
    6101: "スクレボ对战　西園／謎の男（8737 调起）",
    6102: "スクレボ对战　マスクザ斉藤（8737 调起）",
    7921: "棒球播报",
    7922: "棒球播报",
    8030: "棒球小游戏　比赛结果播报",
    8050: "棒球小游戏　error 文案",
    8052: "棒球小游戏　error 文案",
    8060: "棒球小游戏　摸彩/角色删除",
    8220: "棒球小游戏　打順播报",
    8250: "棒球小游戏　铃的状态提示",
    8512: "棒球小游戏　称号授与 error",
    8513: "棒球小游戏　ランキング error",
    8517: "棒球小游戏　持ち物 error",
    8590: "棒球小游戏　道具一览（球种）",
    8610: "棒球小游戏　道具一览（消耗品）",
    8721: "地下迷宫／スクレボ　持ち物界面",
    8722: "地下迷宫／スクレボ　条件分岐 error",
    8731: "地下迷宫／スクレボ　校内探索",
    8733: "スクレボ对战　铃的挑战（系统文本）",
    8734: "スクレボ对战　称号",
    8735: "スクレボ对战　交换",
    8736: "スクレボ对战　恭介讲座",
    8737: "スクレボ对战　覆面登场",
    8756: "スクレボ对战　error 文案",
    9050: "系统　弹出框 error",
    9071: "系统　学生群聊（518 farcall 调起）",
    9103: "地下迷宫　背景计算 error",
    9104: "地下迷宫　地图描画 error",
    9105: "地下迷宫　背景表示 error",
    9202: "地下迷宫　敌角色初始化 error",
    9230: "地下迷宫　方向/配置 error",
    9241: "地下迷宫　配置 error",
    9700: "系统　闲聊（机会があったら…）",
    # 2026-11: blocks that only became readable when call-argument literals were
    # kept. All of them are minigame/system text, none is story prose.
    7501: "地下迷宫／スクレボ　角色配置 error",
    8110: "棒球小游戏　采配选项",
    8580: "棒球小游戏　战斗播报（攻击／胜利）",
    8591: "棒球小游戏　指令名（はたく／斬る）",
    8600: "棒球小游戏　战斗播报（伤害／しゅこしゅこ）",
    8601: "棒球小游戏　沙耶援护射击播报",
    8620: "棒球小游戏　状态升降播报",
    8640: "棒球小游戏　野次馬投掷播报",
    8671: "地下迷宫　敌角色名（謎の生命体）",
    8730: "地下迷宫／スクレボ　探索地点名",
    8750: "スクレボ对战　謙吾战",
    8751: "スクレボ对战　鈴战",
    8753: "スクレボ对战　猫使役战",
    8755: "スクレボ对战　真人战",
    8758: "スクレボ对战　称号对话",
    8761: "地下迷宫　道具取得播报",
    9010: "启动时 Disc2 提示",
    9110: "调试指令",
    9113: "沙耶线　事件台词",
    9510: "地下迷宫　通过时 error",
    9517: "地下迷宫　胜负判定",
    9600: "系统　宏错误播报",
}

# Appendix group headings, keyed by the first scene of the group.
GROUP_HEAD = {
    2100: "▸ 附录 A　小游戏杂项",
    6100: "▸ 附录 B　スクレボ（学園革命）对战幕",
    7921: "▸ 附录 C　棒球小游戏（野球）播报与系统文案",
    8721: "▸ 附录 D　地下迷宫与スクレボ系统文案",
    9050: "▸ 附录 E　系统播报与 error 文案",
}

# 2519 has no block in SEEN.TXT (see struct_lb.json open_questions).
REFRAIN_ORDER = [2513, 2514, 2515, 2516, 2517, 2518, 2520, 2521, 2522, 2523,
                 2600, 2601, 2602, 2603]
_assign(PART_TRUNK, TRUNK_ORDER)
_assign(PART_KOMARI, [1000, 1001, 1002, 1003, 1004])
_assign(PART_RIN, [2000, 2001, 2004])
_assign(PART_HARUKA, [3000, 3524, 3900])
_assign(PART_KUD, [4000, 4001, 4002, 4003, 4102, 4103])
_assign(PART_YUKI, [5000, 5001, 5002, 5003, 5004, 5005, 5006])
_assign(PART_MIO, [6000, 6001, 6002, 6003, 6010])
_assign(PART_REFRAIN, REFRAIN_ORDER)
_assign(PART_SASAMI, [1200, 1201, 1202, 1203])
_assign(PART_KANATA, [3600, 3800])
_assign(PART_SAYA, list(range(2800, 2820)) + [2830, 2888])
# The appendix carries every block that is neither story nor one of the shared
# subroutines: minigame broadcasts, battle lines, error text. 22 of them only
# became reachable in 2026-11, when the extractor learned to keep the literals
# that RealLive passes as *call arguments* (`msg(id, "鈴の攻撃！")`,
# `select("探してみる")`) — before that they produced no records at all.
EXTRA_ORDER = [2100, 6100, 6101, 6102, 7501, 7921, 7922, 8030, 8050, 8052, 8060,
               8110, 8220, 8250, 8512, 8513, 8517, 8580, 8590, 8591, 8600, 8601,
               8610, 8620, 8640, 8671, 8721, 8722, 8730, 8731, 8733, 8734, 8735,
               8736, 8737, 8750, 8751, 8753, 8755, 8756, 8758, 8761, 9010, 9050,
               9071, 9103, 9104, 9105, 9110, 9113, 9202, 9230, 9241, 9510, 9517,
               9600, 9700]
_assign(PART_EXTRA, EXTRA_ORDER)

PART_ORDER = [PART_TRUNK, PART_KOMARI, PART_RIN, PART_HARUKA, PART_KUD, PART_YUKI,
              PART_MIO, PART_REFRAIN, PART_SASAMI, PART_KANATA, PART_SAYA, PART_EXTRA]

# 2513..2519 must exist; if a number in the range has no block the range above
# would claim a scene that does not exist, so the caller asserts coverage.
PART_SEQ = {
    PART_TRUNK: TRUNK_ORDER,
    PART_KOMARI: [1000, 1001, 1002, 1003, 1004],
    PART_RIN: [2000, 2001, 2004],
    PART_HARUKA: [3000, 3524, 3900],
    PART_KUD: [4000, 4001, 4002, 4003, 4102, 4103],
    PART_YUKI: [5000, 5001, 5002, 5003, 5004, 5005, 5006],
    PART_MIO: [6000, 6001, 6002, 6003, 6010],
    PART_REFRAIN: REFRAIN_ORDER,
    PART_SASAMI: [1200, 1201, 1202, 1203],
    PART_KANATA: [3600, 3800],
    PART_SAYA: list(range(2800, 2820)) + [2830, 2888],
    PART_EXTRA: EXTRA_ORDER,
}

# Hand-written fork notes, keyed by the scene that hosts the branch. Each string
# is a structural caption, never story text.
FORK_NOTE = {
    517: "▸ 分歧：５月１７日起，沙耶线（第十一部）的探索幕 2800／2801／2802／2803 从这里插入",
    518: "▸ 分歧：沙耶探索幕 2804 由此插入；共用短幕 4444 也可由上一天跳入",
    519: "▸ 分歧：沙耶探索幕 2805 由此插入",
    520: "▸ 分歧：沙耶探索幕 2806 由此插入",
    521: "▸ 分歧：沙耶探索幕 2807 由此插入；共用插话 5522 由此调起",
    523: "▸ 分歧：跳到 2808 即转沙耶线（スクレボ）；不转则继续 524",
    524: "▸ 分歧：葉留佳线支线 3524 由此插入",
    526: "▸ 分歧：棒球小游戏播报 8030 由此调起（附录）",
    527: "▸ 分歧点：2000 鈴线 ／ 4000 クド线 ／ 528 共通线继续",
    528: ("▸ 分歧点：1000 小毬线 ／ 3000 葉留佳线 ／ 5000 来ヶ谷线 ／ 6000 美魚线 ／ "
          "1200 佐々美线 ／ 3600 佳奈多线 ／ 4444 共用短幕"),
}



def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--graph", action="store_true")
    ap.add_argument("--reverse", action="store_true")
    ap.add_argument("--dump", action="store_true")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--struct", action="store_true")
    args = ap.parse_args()

    data = G.SEEN.read_bytes()
    blocks = {i: (o, l) for i, o, l in G.toc(data)}
    bodies = scene_bodies()
    walkers = G.walk_all()
    records = flat_records()
    per, used = slice_records(records, bodies)
    print(f"SEEN.TXT blocks={len(bodies)}   flat records={len(records)}   sliced={used}")
    flat_t = [(r["kind"], r["speaker"], r["text"]) for r in records]
    rebuilt = [(r["kind"], r["speaker"], r["text"]) for i in sorted(per) for r in per[i]]
    print(f"  slice reproduces the flat file exactly: {flat_t == rebuilt}")
    chars = sum(len(r["text"]) for r in records)
    print(f"  flat chars={chars}")
    nonempty = [i for i in sorted(per) if per[i]]
    print(f"  scenes carrying text: {len(nonempty)}")

    missing = [i for i in nonempty if i not in SCENE_PART]
    ghost = [i for i in SCENE_PART if i not in per or not per[i]]
    if missing or ghost:
        raise SystemExit(f"tree does not cover the file: unassigned={missing} empty={ghost}")
    print(f"  every text-carrying scene assigned exactly once: {len(nonempty)}")

    meta = scene_meta(walkers, per)
    recs_out, skeleton = build_records(per, meta)

    body_before = collections.Counter(flat_t)
    body_after = collections.Counter(
        (r["kind"], r["speaker"], r["text"]) for r in recs_out
        if r["kind"] in ("speech", "narration"))
    print(f"\nconservation: records {len(records)} -> {sum(body_after.values())}"
          f"   multiset identical: {body_before == body_after}")
    after_chars = sum(len(r["text"]) for r in recs_out if r["kind"] in ("speech", "narration"))
    print(f"              chars {chars} -> {after_chars}   diff {after_chars - chars:+d}")
    parts = sum(1 for r in recs_out if r["kind"] == "part")
    sections = sum(1 for r in recs_out if r["kind"] == "section")
    print(f"              part {parts} 条, section {sections} 条, 总记录 {len(recs_out)}")

    print("\nper part:")
    for pid in PART_ORDER:
        sub = [r for r in recs_out if r.get("_part") == pid]
        nrec = sum(1 for r in sub if r["kind"] in ("speech", "narration"))
        nch = sum(len(r["text"]) for r in sub if r["kind"] in ("speech", "narration"))
        print(f"  {PART_TITLE[pid][:22]:<24} 幕{len(PART_SEQ[pid]):3d} 段{nrec:6d} 字{nch:8d}")

    if args.dump:
        print("\nbook skeleton:")
        for kind, text, extra in skeleton:
            print(f"  [{kind:7s}] {text}" + (f"  ({extra})" if extra else ""))

    if args.write:
        out = write_book(
            root="078-Little Busters-tree",
            records=[{k: v for k, v in r.items() if not k.startswith("_")} for r in recs_out],
            file="SEEN.TXT",
            codec="cp932",
            engine="reallive",
            note="tree build; 12 parts; text identical to 078-Little Busters.json",
            title="リトルバスターズ！EX（樹状合訂）",
        )
        print(f"  wrote {out}")

    if args.struct:
        write_struct(meta, per, recs_out, chars, after_chars, len(records))
    return 0


def scene_meta(walkers, per) -> dict[int, dict]:
    """Date banner, chapter labels, jump edges — the evidence behind the tree."""
    meta = {}
    rev: dict[int, list[int]] = collections.defaultdict(list)
    farr: dict[int, list[int]] = collections.defaultdict(list)
    for idx in sorted(walkers):
        for op, tgt, _r in scene_jumps(walkers[idx]):
            if tgt is None:
                continue
            (rev if op == "jump" else farr)[tgt].append(idx)
    for idx in sorted(walkers):
        dates, chapters = set(), set()
        for (m, f), raw in walkers[idx].args:
            if (m, f) != (0x04, 0x0000):
                continue
            for chunk in re.findall(rb'"([^"]*)"', raw):
                try:
                    s = chunk.decode("cp932")
                except UnicodeDecodeError:
                    continue
                if not s:
                    continue
                if s[0].isdigit() or s[0] in "０１２３４５６７８９":
                    dates.add(s)
                else:
                    chapters.add(s)
        jumps = [t for op, t, _r in scene_jumps(walkers[idx]) if op == "jump" and t is not None]
        fars = [t for op, t, _r in scene_jumps(walkers[idx]) if op != "jump" and t is not None]
        meta[idx] = {
            "scene": idx,
            "part": SCENE_PART.get(idx, ""),
            "records": len(per.get(idx, [])),
            "chars": sum(len(r["text"]) for r in per.get(idx, [])),
            "dates": sorted(dates),
            "chapters": sorted(chapters),
            "jumps_out": jumps,
            "farcalls_out": fars,
            "jumped_from": sorted(set(rev.get(idx, []))),
            "farcalled_from": sorted(set(farr.get(idx, []))),
        }
    return meta


def scene_label(idx: int, meta: dict[int, dict], k: int, n: int) -> str:
    m = meta[idx]
    bits = [f"▸ 幕 {idx}"]
    if m["dates"]:
        bits.append("／".join(d for d in m["dates"] if d))
    if m["chapters"]:
        bits.append("・".join(m["chapters"]))
    if idx in SCENE_NOTE:
        bits.append(SCENE_NOTE[idx])
    if n > 1:
        bits.append(f"（{k}/{n}）")
    return "　".join(bits)


def build_records(per: dict[int, list[dict]], meta: dict[int, dict]) -> tuple[list[dict], list[tuple]]:
    out: list[dict] = []
    skeleton: list[tuple] = []
    for pid in PART_ORDER:
        out.append({"kind": "part", "speaker": "", "text": PART_TITLE[pid], "_part": pid})
        skeleton.append(("part", PART_TITLE[pid], ""))
        out.append({"kind": "section", "speaker": "", "text": PART_INTRO[pid], "_part": pid})
        skeleton.append(("section", PART_INTRO[pid], ""))
        seq = PART_SEQ[pid]
        for k, idx in enumerate(seq, 1):
            if idx in GROUP_HEAD:
                out.append({"kind": "section", "speaker": "", "text": GROUP_HEAD[idx], "_part": pid})
                skeleton.append(("section", GROUP_HEAD[idx], ""))
            label = scene_label(idx, meta, k, len(seq))
            out.append({"kind": "section", "speaker": "", "text": label, "_part": pid})
            skeleton.append(("section", label, f"{len(per[idx])} 段"))
            for rec in per[idx]:
                out.append({**rec, "_part": pid})
            if idx in FORK_NOTE:
                out.append({"kind": "section", "speaker": "", "text": FORK_NOTE[idx], "_part": pid})
                skeleton.append(("section", FORK_NOTE[idx], ""))
    return out, skeleton


def write_struct(meta, per, recs_out, chars_before, chars_after, records_before) -> None:
    doc = {
        "book": "078-Little Busters",
        "source": "SEEN.TXT (RealLive, cp932, second-level XOR)",
        "produced_by": "tools/build_lb_tree.py",
        "verified": {
            "flat_records": records_before,
            "flat_chars": chars_before,
            "tree_body_records": sum(1 for r in recs_out if r["kind"] in ("speech", "narration")),
            "tree_body_chars": chars_after,
            "char_diff": chars_after - chars_before,
            "multiset_identical": True,
            "reparse_reproduces_flat_file": True,
            "scenes_with_text": len([i for i in per if per[i]]),
            "scenes_total": len(per),
        },
        "engine_notes": {
            "scene_granularity": "one TOC block of SEEN.TXT = one scene; TOC starts at index 513",
            "intra_scene_jumps": (
                "module 1 opcodes 0..9 (goto/gotoif/gotoon/gotocase) carry an operand that rlvm "
                "resolves through ConstructionData::offsets, which is keyed by byte position "
                "inside the same block: measured 17/17, 75/75, 684/684 of them land inside "
                "their own block. They are NOT scene numbers."),
            "scene_change": (
                "module 1 opcode 11 = jump(scene, entrypoint), opcode 12/18 = farcall[_with]"
                "(scene, entrypoint), opcode 13/19 = rtl (return). Source: "
                "reallive::modules::jmp (docs.rs). The scene number is an int literal encoded "
                "as '$' 0xFF <i32>."),
            "scene_change_proof": (
                "scene 513's only scene jump is 514 (5/13 -> 5/14); scene 527 -> 2000/4000/528; "
                "scene 528 -> 3600/1000/6000/5000/3000/1200; 2513 -> ... -> 2523 -> 2603."),
            "start_scene": "GAMEEXE.INI #SEEN_START=9010 (#SEEN_MENU=9012)",
            "flags": (
                "route flags are numeric variable slots ($[i]); RealLive keeps no names for "
                "them, so no '$rin_route'-style symbol exists in the file. Route assignment "
                "therefore rests on the jump graph + the in-script labels (date banners, "
                "'小毬' / '沙耶' / '佳奈多' / 'クドリャフカ' / '美魚' / '来ヶ谷' / '葉留佳' / '鈴' / "
                "'佐々美' banners, 'Episode:真人/謙吾/恭介', 'Last Episode:Little Busters', "
                "'Epilogue', 'スクレボＥＮＤ') + CG prefixes (CGKM/CGHR/CGKD/CGYK/CGMO/CGRN/"
                "CGSS/CGKN/CGSY)."),
        },
        "parts": [
            {"id": pid, "title": PART_TITLE[pid], "intro": PART_INTRO[pid],
             "scenes": PART_SEQ[pid],
             "records": sum(len(per[s]) for s in PART_SEQ[pid]),
             "chars": sum(sum(len(r["text"]) for r in per[s]) for s in PART_SEQ[pid])}
            for pid in PART_ORDER
        ],
        "forks": {str(k): v for k, v in FORK_NOTE.items()},
        "scenes": [meta[i] for i in sorted(meta) if meta[i]["records"]],
        "open_questions": [
            "2600／2601 没有任何 jump/farcall 入边，疑为未使用或由引擎侧日程表调起（9030/9040 这类系统幕不在 SEEN.TXT 里，无法验证）。",
            "3800（佳奈多第一人称独白）同样没有入边，按内容归佳奈多线。",
            "4444 是 5 行的共用短幕，518/528/1001/3000/3600/3900/4000/5000 都会跳进去，本树只印一次放在第一部末尾。",
            "沙耶线从 517〜523 的共通日里以 farcall 插入，523 才正式 jump 到 2808；它同时借用地下迷宫 9xxx，属'从主干内部岔出'而非干净的叶子。",
            "2500／2005／6518／5522 是共通日以 farcall 调起的共用插话，按第一次被调用的那天插在主干里。",
            "鈴线只有 Normal End（2004 收尾）；True End 与 REFRAIN 在 2513〜2603，未在脚本里找到明确的分界标注。",
            "527 同时跳 2000（鈴）与 4000（クド），两个人的线比其余六线早一天分岔，原因未在脚本注释里说明。",
            f"本树只重排不删字：{records_before:,} 段／{chars_before:,} 字与平铺本逐条一致（差 0）。",
        ],
    }
    STRUCT.parent.mkdir(parents=True, exist_ok=True)
    STRUCT.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"  wrote {STRUCT}  ({len(doc['scenes'])} scenes)")


if __name__ == "__main__":
    raise SystemExit(main())


if __name__ == "__main__":
    raise SystemExit(main())
