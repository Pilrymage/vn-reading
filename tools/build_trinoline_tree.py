#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Rebuild 088-Trinoline as a route tree (part/section) with zero prose loss.

Evidence, all read back from the shipped scripts (`scr.paz`, key "Trinoline (en
steam)/scr") rather than from a guide:

* scripts are a `.sc` chain: every file ends in `.chain <next>.sc`, so the
  file-number order is the play order (A50 -> A00 -> ... -> A18);
* `#include` puts one script inside another (K09 includes K09_PRE, K55 includes
  K55_PRE/B/C), so those sub-scenes must be printed *before* their host;
* `.setGlobal A_START/B/C`, `A17_CLEAR`, `A18_CLEAR`, `B18_CLEAR`, `C30_CLEAR`,
  `K16_CLEAR`, `BC_CLEAR`, `ALL_CLEAR` mark route clears;
* `.movie ed_sara / ep_sara` at A17/A18, `ed_shirone` at B18, `ed_yuri` at C30,
  `op` at K16 name the routes outright;
* `.select` at K09 ("Hear Sara's thoughts:AROUTE / Stay true to my feelings:
  KROUTE") and at K55 (B/C) are the two forks; K55 additionally sets
  `route = 2/3` before chaining into B00/C01;
* the (excluded) `test.sc` debug menu spells the mapping in Japanese:
  `沙羅:A 白音:B 結衣:C`.

Prose is never re-extracted: the existing record is cut into its 106 per-scene
blocks (the record already has one `part` per `.sc`) and those blocks are
re-emitted once each, in route order. Conservation is asserted, not assumed.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from emit import TEXT_KINDS, write_book  # noqa: E402
from engine_paz import PazArchive, load_keys  # noqa: E402

ROOT = "088-Trinoline"
TREE = "088-Trinoline-tree"
SRC = Path(__file__).resolve().parent.parent / "data" / "nitro_records" / f"{ROOT}.json"
EXTRACT_ROOT = Path(r"F:\Galgame\_extract\088-Trinoline")
ARCHIVE = EXTRACT_ROOT / "scr.paz"
KEY = ("Trinoline (en steam)", "scr")

# ---------------------------------------------------------------- the tree plan
# Ordered scene ids per part. Every id must come from the record's `part`
# records exactly once (asserted at the end).
PARTS: list[tuple[str, str, list[str]]] = [
    ("第一部　共通线（K00–K16）", "共通",
     ["K00", "K01", "K02", "K03", "K04", "K05", "K06", "K07", "K08", "K09_PRE",
      "K09", "K10", "K11", "K12_STEAM", "K13_STEAM", "K14", "K15_STEAM", "K16"]),
    ("第二部　共通线后篇・新循环（K50–K55）", "共通后篇",
     ["K50", "K51", "K52", "K53", "K54", "K55_PRE"]),
    ("第三部　沙羅线（A00–A17）", "沙羅",
     ["K09_2", "A00", "A01", "A02", "A03", "A04", "A05", "A06", "A07_STEAM",
      "A08", "A09_STEAM", "A10", "A11", "A12", "A13_STEAM", "A13_2", "A14",
      "A15", "A16_1", "A16_2", "A17"]),
    ("第四部　白音线（B00–B19）", "白音",
     ["K55_B", "B00", "B01", "B02", "B03", "B04", "B05", "B06", "B07", "B08",
      "B09_STEAM", "B10", "B11", "B12", "B13", "B14", "B15", "B16", "B17",
      "B18", "B19"]),
    ("第五部　結衣线（C01–C30）", "結衣",
     ["K55_C", "C01", "C02", "C03", "C04", "C05", "C06", "C07", "C08", "C09",
      "C10", "C11_STEAM", "C12", "C13", "C14_STEAM", "C15", "C16", "C17",
      "C18", "C19", "C20", "C21", "C22", "C23", "C24", "C25", "C26", "C27",
      "C28", "C29", "C30"]),
    ("第六部　附加・变体（无上游连接）", "附加",
     ["A17H_STEAM", "B09H_STEAM", "B12H_STEAM", "B17H_STEAM", "C18H_STEAM",
      "C29H_STEAM", "K14H_STEAM", "K60", "K61"]),
]
# `#include` order: a sub-scene is played before the script that includes it.
BEFORE = {"K09_PRE": "K09"}
# scenes the chain never reaches (no other .sc chains to them)
NO_PARENT = {"K50", "K60", "K61", "K09_PRE", "A17H_STEAM", "B09H_STEAM",
             "B12H_STEAM", "B17H_STEAM", "C18H_STEAM", "C29H_STEAM",
             "K14H_STEAM"}
ED_MOVIE = {"A17": "ED ed_sara", "A18": "EP ep_sara", "B18": "ED ed_shirone",
            "C30": "ED ed_yuri", "K16": "OP op.avi"}
CLEAR_FLAG = {"A17": "A17_CLEAR", "A18": "A18_CLEAR・A_CLEAR・ALL_CLEAR",
              "B18": "B18_CLEAR・B_CLEAR", "C30": "C30_CLEAR・C_CLEAR",
              "K16": "K16_CLEAR"}
ENTRY_NOTE = {
    "共通": ("▸ 入口：K00 是共通线首幕（A50／B50／C50 三个 `.set route=1/2/3` 的 stub "
             "只把它各自接到 A00／B00／C01，本作没有任何 .sc 以 .chain 指向它们，"
             "启动由 .sc 层之外决定）。K16 播 op.avi 并置 K16_CLEAR，.chain K51。"),
    "共通后篇": ("▸ 本段为 B／C 两条线共用的后篇：K16 之后 .chain 进来，K50 是另一个无上游"
                 "连接的入口（正文是「…that ending had summoned forth a new beginning」的"
                 "回顾 + 新循环开场，与 K61 有 31/41 句重合），两者都 .chain K51。"),
    "沙羅": ("▸ 入口：共通线 K09 的菜单「Hear Sara's thoughts」→ .chain K09_2 → A00。"
             "A18 无正文，只播 ep_sara 并置 A18_CLEAR／A_CLEAR／ALL_CLEAR。"),
    "白音": ("▸ 入口：K55 菜单 label1 置 route=2 → #include K55_B → .chain B00。"
             "另有无正文入口 B50（set route=2 → B00）与 K60_B（#include K60+K55_PRE+"
             "K55_B → .chain B50），二者都不被任何 .sc 以 .chain 指向。"),
    "結衣": ("▸ 入口：K55 菜单 label2 置 route=3 → #include K55_C → .chain C01。"
             "另有无正文入口 C50（set route=3 → C01）与 K60_C（#include K60+K55_PRE+"
             "K55_C → .chain C50），二者都不被任何 .sc 以 .chain 指向。"),
    "附加": ("▸ 本部 9 个场景没有任何 .sc 以 .chain 指向：7 个 *H_STEAM 是同一幕的 H 变体"
             "（R18 补丁 Tritoline_en_R18Patch 安装后是否由引擎按命名挑用，未验证）；"
             "K60／K61 是另一套开场与结局文本，只能从标题／鉴赏菜单进入。"
             "K60_B／K60_C 无正文，因此不在书里。"),
}

SCENE_RE = re.compile(r"^Scene\s+(\S+)$")


def load_script_facts() -> dict[str, dict]:
    """msg count, .movie/.chain/.select/.setGlobal/.if facts per scene stem."""
    key = load_keys()[KEY[0]][KEY[1]]
    arc = PazArchive(ARCHIVE, key)
    out: dict[str, dict] = {}
    for e in arc.entries:
        if not e.name.lower().endswith(".sc") or e.name.lower() == "test.sc":
            continue
        stem = Path(e.name).stem
        txt = arc.read(e).decode("utf-8", "replace")
        lines = [ln.strip() for ln in txt.splitlines()]
        out[stem] = {
            "msgs": sum(1 for ln in lines if ln.startswith(".message")),
            "chain": [ln.split(None, 1)[1] for ln in lines if ln.startswith(".chain ")],
            "select": [ln for ln in lines if ln.startswith(".select")],
            "flags": [ln.split(None, 1)[1] for ln in lines if ln.startswith(".setGlobal ")],
            "movies": [ln.split()[2] for ln in lines if ln.startswith(".movie")],
            "ifs": [ln for ln in lines if ln.startswith(".if ")],
            "includes": [ln.split(None, 1)[1] for ln in lines if ln.startswith("#include ")],
            "bytes": len(txt),
        }
    return out


def split_blocks(records: list[dict]) -> tuple[list[str], dict[str, list[dict]]]:
    """Cut the flat record at its `part` markers -> (scene ids, per-scene prose)."""
    order: list[str] = []
    blocks: dict[str, list[dict]] = {}
    cur: str | None = None
    for rec in records:
        if rec["kind"] == "part":
            m = SCENE_RE.match(rec["text"].strip())
            if not m:
                raise SystemExit(f"unexpected part title: {rec['text']!r}")
            cur = m.group(1)
            if cur in blocks:
                raise SystemExit(f"duplicate scene {cur}")
            order.append(cur)
            blocks[cur] = []
            continue
        if cur is None:
            raise SystemExit(f"prose before any part: {rec['text'][:40]!r}")
        blocks[cur].append(rec)
    return order, blocks


def chars(recs: list[dict]) -> int:
    return sum(len(r["text"]) for r in recs if r["kind"] in TEXT_KINDS)


def scene_section(idx: int, stem: str, facts: dict, nrec: int) -> str:
    f = facts.get(stem, {})
    tags = []
    if stem in ED_MOVIE:
        tags.append(ED_MOVIE[stem])
    if stem in CLEAR_FLAG:
        tags.append("通关标记 " + CLEAR_FLAG[stem])
    if stem in BEFORE:
        tags.append(f"先于 {BEFORE[stem]} 播放（#include）")
    if stem.endswith("H_STEAM"):
        tags.append("H 变体，本作无上游连接")
    elif stem in NO_PARENT:
        tags.append("无上游连接")
    if f.get("select"):
        tags.append("菜单分歧")
    if f.get("msgs") == 0:
        tags.append("无正文，仅流程")
    head = f"第 {idx} 幕　{stem}"
    tail = "　· ".join(tags)
    return f"{head}（{nrec} 段）" + (f"　· {tail}" if tail else "")


def main() -> int:
    src = json.loads(SRC.read_text(encoding="utf-8"))
    facts = load_script_facts()
    order, blocks = split_blocks(src["records"])

    planned = [s for _, _, ids in PARTS for s in ids]
    missing = [s for s in order if s not in planned]
    extra = [s for s in planned if s not in blocks]
    dup = [s for s in planned if planned.count(s) > 1]
    if missing or extra or dup:
        raise SystemExit(f"plan mismatch: unplanned={missing} unknown={extra} dup={dup}")

    flat_chars = chars(src["records"])
    records: list[dict] = []
    emitted: list[str] = []
    part_rows = []

    # informational: where the printed order is *not* a plain .chain hop
    breaks = []
    for _, _, ids in PARTS:
        for a, b in zip(ids, ids[1:]):
            chain = [Path(c).stem for c in facts.get(a, {}).get("chain", [])]
            if b not in chain:
                breaks.append(f"{a} -> {b}（{a} 的 .chain={chain or '无'}）")
    print("chain-order deviations:", *breaks, sep="\n  ")

    for part_title, label, ids in PARTS:
        body = [r for s in ids for r in blocks[s]]
        part_chars = chars(body)
        part_rows.append((part_title, len(ids), len(body), part_chars))
        records.append({"kind": "part", "speaker": "", "text": part_title})
        first, last = ids[0], ids[-1]
        records.append({
            "kind": "section", "speaker": "",
            "text": (f"{label} {len(ids)} 幕 / {len(body)} 段 / {part_chars} 字"
                     f"：{first} → {last}，按脚本 .chain 顺序；"
                     f"幕标题带 ED／OP／分歧／接续／变体标记。"),
        })
        if label in ENTRY_NOTE:
            records.append({"kind": "section", "speaker": "",
                            "text": ENTRY_NOTE[label]})
        n = 0
        for stem in ids:
            block = blocks[stem]
            emitted.append(stem)
            if block:
                n += 1
                records.append({"kind": "section", "speaker": "",
                                "text": scene_section(n, stem, facts, len(block))})
                records.extend(block)
            else:
                records.append({"kind": "section", "speaker": "",
                                "text": f"{stem}（无正文，仅流程）"})
            if stem == "K09":
                records.append({"kind": "section", "speaker": "", "text": (
                    "▸ 分歧点 K09（共通线中途，仅当 B／C 已通关时出现）："
                    "① Hear Sara's thoughts → .chain K09_2 → 第三部 沙羅线 A00"
                    "　② Stay true to my feelings（或 BC_CLEAR=0 时强制）→ .chain K10 → 继续共通线")})
            if stem == "K55_PRE":
                records.append({"kind": "section", "speaker": "", "text": (
                    "▸ 分歧点 K55：共通线后篇在此分入两条女主角线。"
                    "脚本判定顺序 ALL_CLEAR→label0／BC_CLEAR→label0（出菜单）／"
                    "B_CLEAR→label2／C_CLEAR→label1；label1 置 route=2 后 #include K55_B "
                    "并 .chain B00（第四部 白音线），label2 置 route=3 后 #include K55_C "
                    "并 .chain C01（第五部 結衣线）。K55 本身无正文。")})

    # conservation: every prose record, once, in a single pass
    tree_chars = chars(records)
    src_prose = [(r["kind"], r["speaker"], r["text"]) for r in src["records"] if r["kind"] in TEXT_KINDS]
    out_prose = [(r["kind"], r["speaker"], r["text"]) for r in records if r["kind"] in TEXT_KINDS]
    same_multiset = sorted(src_prose) == sorted(out_prose)
    once = sorted(emitted) == sorted(blocks) and len(emitted) == len(blocks)
    print(f"prose: src={flat_chars} out={tree_chars} delta={tree_chars - flat_chars}")
    print(f"multiset_equal={same_multiset} scenes_emitted_once={once} "
          f"({len(emitted)}/{len(blocks)})")
    if tree_chars != flat_chars or not same_multiset or not once:
        raise SystemExit("conservation failed")

    out = write_book(
        root=TREE,
        records=records,
        file=src.get("file", ""),
        codec=src.get("codec", ""),
        engine=src.get("engine", ""),
        tag=src.get("tag"),
        note=("树状重排：共通 K00–K16 → 共通后篇 K50–K55 → 沙羅 A／白音 B／結衣 C "
              "+ 附加变体；正文逐段取自 088-Trinoline.json，未增删"),
    )
    report = {
        "root": TREE,
        "source": ROOT,
        "engine": "minori-paz / scr.paz (key 'Trinoline (en steam)' v1)",
        "tree": [{"part": t, "scenes": n, "records": recs, "chars": ch}
                 for t, n, recs, ch in part_rows],
        "routes": {
            "K": "共通线 K00–K16 + 共通线后篇 K50–K55（.chain 顺序，K16 播 op.avi）",
            "A": "沙羅线（ed_sara/ep_sara，A_CLEAR・ALL_CLEAR），入口 K09 菜单 AROUTE",
            "B": "白音线（ed_shirone，B_CLEAR），入口 K55 菜单 label1（route=2）",
            "C": "結衣线（ed_yuri，C_CLEAR），入口 K55 菜单 label2（route=3）",
        },
        "forks": [
            "K09: .if BC_CLEAR == 0 KROUTE；.select Hear Sara's thoughts:AROUTE / "
            "Stay true to my feelings:KROUTE → AROUTE=.chain K09_2 → A00",
            "K55: ALL_CLEAR/BC_CLEAR→label0，B_CLEAR→label2，C_CLEAR→label1；"
            "label1 置 route=2 #include K55_B .chain B00；label2 置 route=3 "
            "#include K55_C .chain C01",
        ],
        "chain_order_deviations": breaks,
        "verification": {
            "flat_records": sum(1 for r in src["records"] if r["kind"] in TEXT_KINDS),
            "flat_chars": flat_chars,
            "tree_records": sum(1 for r in records if r["kind"] in TEXT_KINDS),
            "tree_chars": tree_chars,
            "char_delta": tree_chars - flat_chars,
            "prose_multiset_equal": same_multiset,
            "scenes_emitted_once": once,
            "scene_count": len(blocks),
        },
        "doubts": [
            "A50／B50／C50 是 .set route=1/2/3 + .chain A00/B00/C01 的入口 stub，"
            "没有任何 .sc 以 .chain 指向它们；K09 的 A 分歧是 K09_2 .chain A00，"
            "根本不经过 A50，所以 B／C 两线的启动点只能落在 .sc 之外"
            "（标题菜单或引擎配置），未验证。",
            "K60_B（#include K60+K55_PRE+K55_B → .chain B50）与 K60_C 同样无上游连接，"
            "看起来是「看过某结局后重新进入 B／C 线」的桥；K60 正文是失忆收束，"
            "是否就是 B／C 结局的接续段，脚本里没有明写，未验证。",
            "K50 与 K61 的首段几乎相同（K61 的 41 句有 31 句出现在 K50 的 67 句里），"
            "K50 结尾是「that ending had summoned forth a new beginning」，"
            "按「新循环开场」处理；K61 归入附加，二者谁在何时播放未验证。",
            "7 个 *H_STEAM 场景没有任何 .chain 指向：目录里同时有 "
            "trinoline_en_R18Patch_setup.exe，推测安装补丁后由引擎按「XH_STEAM」命名挑用，"
            "未实测；本树把它们整体放进第六部，正文原样保留。",
            "K09_PRE 与 K55_PRE／K55_B／K55_C 是被 #include 拉进来的子场景，"
            "平铺记录里排在宿主之后，本树按 include 语义移到宿主之前（仅次序，不改文字）。",
            "K55 与 A18／K60_B／K60_C 没有 .message，故书中只有它们的标题／说明，"
            "没有正文；A18 只播 ep_sara 并置 A18_CLEAR／A_CLEAR／ALL_CLEAR。",
        ],
    }
    trial = Path(__file__).resolve().parent.parent / "data" / "engine_trials" / "struct_trino.json"
    trial.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"  -> {trial.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
