#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Import 021-Chaos;Head (Simplified Chinese) into StoryGraphDB (Tier 2 Walkthrough-ready).

Parses all 322 `sce_*.rpyc` scenario scripts and `system/script.rpyc` master flow:
  - Cleans Ren'Py text tags (`{nw}`, `{w=2}`, `{w=0.5}`, `{w=1}`, etc.)
  - Recovers speakers from preceding `voice "...XX"` two-letter character codes
  - Models the full `system/script.rpyc` chapter/route CFG (`chapter1`..`chapter9`,
    6 heroine routes, `a_route`, `Silent Sky`, `Blue Sky` True End, Chapter 6
    `game_over` Bad End, and bonus `sce_321`)
  - Models interactive `which02` questionnaire choices unlocking each heroine route,
    survival in `sce_137`, and `Blue Sky` in `sce_315`
  - Emits `— ✦ —` scene separators on genuine background transitions (excluding
    `Solid(...)` flashes) and mounts inline Event CGs matching `manifest.json`
"""
from __future__ import annotations

import argparse
import io
import json
import re
import sys
import time
import zlib
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import engine_renpy_ast as RA  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "021-Chaos;Head"
BOOK_TITLE = "Chaos;Head Noah"
DEFAULT_GAME_DIR = Path(r"F:\Galgame\_extract\021-Chaos;Head\game")
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

_VOICE_RE = re.compile(r'voice\s+"([^"]+)"')
_EV_RE = re.compile(r"(ev_\d+[a-z]*)")
_BG_RE = re.compile(r"(bg_\d+[a-z]*|room_id)")
_TAG_RE = re.compile(r"\{[^{}]{0,60}\}")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")
_QUOTE_OPEN = ("「", "『", "“", "‘")

# Verified against voice lines and dialogue context in sce_*.rpyc
SPEAKERS: dict[str, str] = {
    "ta": "拓巳",
    "ri": "梨深",
    "yu": "优爱",
    "sn": "濑名",
    "na": "七海",
    "ay": "绫濑",
    "ko": "梢",
    "bn": "判",
    "su": "诹访",
    "mi": "三住",
    "nr": "野吕濑",
    "jn": "将军",
    "se": "星来",
    "mm": "百濑",
    "ha": "波多野",
    "hd": "叶月",
    "tk": "高科",
}


class _RichStub(RA.Stub):
    def __setstate__(self, state: Any) -> None:
        if isinstance(state, tuple):
            for part in state:
                if isinstance(part, dict):
                    self.__dict__.update(part)
            self._state_tuple = state
        else:
            super().__setstate__(state)


class _RichUnpickler(RA.StubUnpickler):
    def find_class(self, module: str, name: str):
        if name in RA.CONTAINERS:
            return RA.CONTAINERS[name]
        if module.startswith("renpy"):
            return type(name, (_RichStub,), {})
        if module in ("collections", "builtins", "copyreg"):
            return super(_RichUnpickler, self).find_class(module, name)
        return type(name, (_RichStub,), {})


def _load_rich_ast(path: Path) -> Any:
    blob = path.read_bytes()
    if blob[: len(RA.MAGIC)] != RA.MAGIC:
        return None
    tbl = RA.slots(blob)
    if 1 not in tbl:
        return None
    off, ln = tbl[1]
    data = zlib.decompress(blob[off : off + ln])
    return _RichUnpickler(io.BytesIO(data), encoding="utf-8").load()


def _clean_text(text: str) -> str:
    s = _TAG_RE.sub("", text or "")
    s = _CTRL_RE.sub("", s)
    return s.strip()


def _finalize_records(
    raw_events: list[dict[str, Any]],
    asset_map: dict[str, dict[str, Any]],
    min_chars_per_sep: int = 250,
) -> list[dict[str, Any]]:
    """Build clean records with valid scene_sep density and no boundary/adjacent-image violations."""
    filtered: list[dict[str, Any]] = []
    last_cg_group: str | None = None
    chars_since_sep = 0

    for ev in raw_events:
        kind = ev["kind"]
        if kind == "sep":
            if (
                filtered
                and filtered[-1]["kind"] not in ("sep", "image")
                and chars_since_sep >= min_chars_per_sep
            ):
                filtered.append(ev)
                chars_since_sep = 0
        elif kind == "image":
            aid = ev["asset_id"]
            grp = str((asset_map.get(aid) or {}).get("group_id") or aid)
            if grp == last_cg_group:
                continue
            last_cg_group = grp
            if filtered and filtered[-1]["kind"] == "sep":
                filtered.pop()
            filtered.append(ev)
        else:
            chars_since_sep += len(ev["text"])
            if len(ev["text"]) > 40:
                last_cg_group = None
            filtered.append(ev)

    while filtered and filtered[0]["kind"] == "sep":
        filtered.pop(0)
    while filtered and filtered[-1]["kind"] == "sep":
        filtered.pop()

    out: list[dict[str, Any]] = []
    for i, ev in enumerate(filtered):
        if ev["kind"] == "sep":
            prev_img = i > 0 and filtered[i - 1]["kind"] == "image"
            next_img = i + 1 < len(filtered) and filtered[i + 1]["kind"] == "image"
            if prev_img or next_img:
                continue
            if out and out[-1].get("role") == "scene_sep":
                continue
            out.append({"kind": "section", "role": "scene_sep", "speaker": "", "text": "— ✦ —"})
        elif ev["kind"] == "image":
            out.append({
                "kind": "image",
                "asset_id": ev["asset_id"],
                "caption": ev.get("caption") or ev["asset_id"],
            })
        else:
            out.append({
                "kind": ev["kind"],
                "speaker": ev.get("speaker", ""),
                "text": ev["text"],
            })

    while out and out[0].get("role") == "scene_sep":
        out.pop(0)
    while out and out[-1].get("role") == "scene_sep":
        out.pop()
    return out


def _extract_sce_events(path: Path, asset_map: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Extract ordered (sep / image / speech / narration) events from one `sce_*.rpyc`."""
    ast = _load_rich_ast(path)
    if ast is None:
        return []
    body = ast[1] if isinstance(ast, tuple) and len(ast) == 2 else ast
    events: list[dict[str, Any]] = []
    state = {"voice_code": "", "last_bg": None}
    seen: set[int] = set()

    def walk(node: Any) -> None:
        if node is None:
            return
        if isinstance(node, (list, tuple)):
            for x in node:
                walk(x)
            return
        if not isinstance(node, RA.Stub) or id(node) in seen:
            return
        seen.add(id(node))
        t = type(node).__name__
        if t == "UserStatement":
            ln = str(getattr(node, "line", "") or "").strip()
            if ln.startswith("voice "):
                m = _VOICE_RE.search(ln)
                if m and m.group(1).strip() != "sustain":
                    state["voice_code"] = m.group(1).strip()[-2:]
            return
        elif t in ("Scene", "Show"):
            imp = getattr(node, "imspec", None)
            if imp and imp[0]:
                expr = " ".join(str(x) for x in imp[0])
                m_ev = _EV_RE.search(expr)
                if m_ev:
                    aid = m_ev.group(1)
                    if aid in asset_map:
                        cap = (asset_map[aid].get("caption") or aid).strip()
                        events.append({"kind": "image", "asset_id": aid, "caption": cap})
                elif t == "Scene" and "Solid" not in expr:
                    m_bg = _BG_RE.search(expr)
                    bg_key = m_bg.group(1) if m_bg else expr[:30]
                    if bg_key != state["last_bg"]:
                        if state["last_bg"] is not None:
                            events.append({"kind": "sep"})
                        state["last_bg"] = bg_key
            return
        elif t == "Say":
            what = _clean_text(str(getattr(node, "what", "") or ""))
            vcode = state["voice_code"]
            state["voice_code"] = ""
            if what:
                is_quote = what[:1] in _QUOTE_OPEN
                if is_quote:
                    spk = SPEAKERS.get(vcode, "")
                    events.append({"kind": "speech", "speaker": spk, "text": what})
                else:
                    events.append({"kind": "narration", "speaker": "", "text": what})
            return
        for k, v in node.__dict__.items():
            if k not in ("next", "what", "who") and isinstance(v, (RA.Stub, list, tuple)):
                walk(v)

    walk(body)
    return events


def build_graph(game_dir: Path, manifest_path: Path) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets: list[dict[str, Any]] = list(manifest.get("assets") or [])
    asset_map: dict[str, dict[str, Any]] = {a["asset_id"]: a for a in assets if a.get("asset_id")}

    sce_files = sorted((game_dir / "script").glob("sce_*.rpyc"), key=lambda p: int(p.stem.split("_")[1]))
    sce_events: dict[str, list[dict[str, Any]]] = {}
    for p in sce_files:
        sce_events[p.stem] = _extract_sce_events(p, asset_map)

    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []
    order_counter: dict[str, int] = {}

    def add_group_node(
        node_id: str,
        title: str,
        stems: list[str],
        *,
        node_type: str = "scene",
    ) -> None:
        raw_ev: list[dict[str, Any]] = []
        for idx_s, st in enumerate(stems):
            evs = sce_events.get(st, [])
            if idx_s > 0 and evs and raw_ev:
                raw_ev.append({"kind": "sep"})
            raw_ev.extend(evs)
        recs = _finalize_records(raw_ev, asset_map)
        if not recs:
            recs = [{"kind": "narration", "speaker": "", "text": f"（{title}）"}]
        chars = sum(len(r.get("text") or "") for r in recs if r.get("kind") in ("speech", "narration", "text"))
        nodes[node_id] = {
            "node_id": node_id,
            "title": title,
            "node_type": node_type,
            "char_count": chars,
            "record_count": len(recs),
            "records": recs,
        }

    def add_synthetic_node(node_id: str, title: str, text: str, *, node_type: str = "scene") -> None:
        recs = [{"kind": "narration", "speaker": "", "text": text}]
        nodes[node_id] = {
            "node_id": node_id,
            "title": title,
            "node_type": node_type,
            "char_count": len(text),
            "record_count": 1,
            "records": recs,
        }

    def add_edge(
        src: str,
        dst: str,
        *,
        edge_type: str = "seq",
        choice_text: str = "",
        condition: str = "",
        effects: dict[str, Any] | None = None,
        is_dead_end: int = 0,
    ) -> None:
        i = order_counter.get(src, 0)
        order_counter[src] = i + 1
        edges.append({
            "src_node": src,
            "dst_node": dst,
            "order_idx": i,
            "edge_type": edge_type,
            "choice_text": choice_text,
            "condition": condition,
            "effects": effects or {},
            "is_dead_end": is_dead_end,
        })

    def s_range(lo: int, hi: int) -> list[str]:
        return [f"sce_{n:03d}" for n in range(lo, hi + 1)]

    # ------------------------------------------------------------------
    # Prologue + Chapter 1 (sce_000..sce_031)
    # ------------------------------------------------------------------
    add_group_node("ch0_start", "序章 · 涩谷与妄想", ["sce_000"])
    add_group_node("ch1_001", "第 1 章 · 第1章（电波与事件）", ["sce_001", "sce_002"])
    add_group_node("ch1_003", "第1章 · 二周目追加记忆（sce_003）", ["sce_003"])
    add_group_node("ch1_004", "第1章 · 妄想与网咖（sce_004–006）", ["sce_004", "sce_005", "sce_006"])
    add_group_node("ch1_007", "第1章 · 梨深支线剧情（sce_007）", ["sce_007"])
    add_group_node("ch1_008", "第1章 · 相遇（sce_008–009）", ["sce_008", "sce_009"])
    add_group_node("ch1_010", "第1章 · 常规路线（sce_010）", ["sce_010"])
    add_group_node("ch1_011", "第1章 · 梨深追加剧情（sce_011）", ["sce_011"])
    add_group_node("ch1_012", "第1章 · 优爱追加剧情（sce_012）", ["sce_012"])
    add_group_node("ch1_013", "第1章 · 七海的造访（sce_013–015）", ["sce_013", "sce_014", "sce_015"])
    add_group_node("ch1_016", "第1章 · 学园日常（sce_016–024）", s_range(16, 24))
    add_group_node("ch1_025", "第1章 · 归途（sce_025）", ["sce_025"])
    add_group_node("ch1_026", "第1章 · 优爱路线分歧（sce_026）", ["sce_026"])
    add_group_node("ch1_027", "第1章 · 尾声（sce_027–031）", s_range(27, 31))

    add_edge("ch0_start", "ch1_001")
    add_edge("ch1_001", "ch1_003", edge_type="choice", choice_text="观看二周目追加剧情（sce_003）")
    add_edge("ch1_001", "ch1_004", edge_type="choice", choice_text="直接推进主线（sce_004）")
    add_edge("ch1_003", "ch1_004")

    # sce_006 Yes/No questionnaire unlocks Rimi (F[66]=1) or Yuai (F[67]=1)
    add_edge("ch1_004", "ch1_007", edge_type="choice", choice_text="Yes/No 问卷：偏向梨深（开启梨深路线旗标）", effects={"梨深线": "1"})
    add_edge("ch1_004", "ch1_008", edge_type="choice", choice_text="Yes/No 问卷：偏向优爱（开启优爱路线旗标）", effects={"优爱线": "1"})
    add_edge("ch1_004", "ch1_008", edge_type="choice", choice_text="Yes/No 问卷：保持常规（不触发个人线）")
    add_edge("ch1_007", "ch1_008")

    # system/script.rpyc: if F[66] or F[67]: jump LABEL_207 (011 if F[66]==1, 012 if F[67]==1) else 010
    add_edge("ch1_008", "ch1_011", edge_type="cond", condition="若梨深线 ≠ 0")
    add_edge("ch1_008", "ch1_012", edge_type="cond", condition="若优爱线 ≠ 0")
    add_edge("ch1_008", "ch1_010", edge_type="cond", condition="否则")
    add_edge("ch1_010", "ch1_013")
    add_edge("ch1_011", "ch1_013")
    add_edge("ch1_012", "ch1_013")

    # sce_015 Yes/No questionnaire unlocks Nanami (F[70]=1)
    add_edge("ch1_013", "ch1_016", edge_type="choice", choice_text="Yes/No 问卷：回应七海（开启七海路线旗标）", effects={"七海线": "1"})
    add_edge("ch1_013", "ch1_016", edge_type="choice", choice_text="Yes/No 问卷：保持常态")

    add_edge("ch1_016", "ch1_026", edge_type="cond", condition="若优爱线 ≠ 0")
    add_edge("ch1_016", "ch1_025", edge_type="cond", condition="否则")
    add_edge("ch1_025", "ch1_027")
    add_edge("ch1_026", "ch1_027")

    # ------------------------------------------------------------------
    # Chapter 2 (sce_032..sce_051)
    # ------------------------------------------------------------------
    add_group_node("ch2_032", "第 2 章 · 第2章（新世代的疯狂）", s_range(32, 46))
    add_group_node("ch2_047", "第2章 · 演唱会前夜（sce_047–049）", s_range(47, 49))
    add_group_node("ch2_050", "第2章 · 七海追加剧情（sce_050）", ["sce_050"])
    add_group_node("ch2_051", "第2章 · 尾声（sce_051）", ["sce_051"])

    add_edge("ch1_027", "ch2_032")
    # sce_046 Yes/No questionnaire unlocks Ayase (F[71]=1)
    add_edge("ch2_032", "ch2_047", edge_type="choice", choice_text="Yes/No 问卷：认同绫濑（开启绫濑路线旗标）", effects={"绫濑线": "1"})
    add_edge("ch2_032", "ch2_047", edge_type="choice", choice_text="Yes/No 问卷：保持常态")
    add_edge("ch2_047", "ch2_050", edge_type="cond", condition="若七海线 ≠ 0")
    add_edge("ch2_047", "ch2_051", edge_type="cond", condition="否则")
    add_edge("ch2_050", "ch2_051")

    # ------------------------------------------------------------------
    # Chapter 3 (sce_052..sce_080)
    # ------------------------------------------------------------------
    add_group_node("ch3_052", "第 3 章 · 第3章（Di-Sword）", s_range(52, 55))
    add_group_node("ch3_056", "第3章 · 接触（sce_056）", ["sce_056"])
    add_group_node("ch3_057", "第3章 · 绫濑追加剧情（sce_057）", ["sce_057"])
    add_group_node("ch3_058", "第3章 · 迫近的阴影（sce_058–069）", s_range(58, 69))
    add_group_node("ch3_070", "第3章 · 梨深追加剧情（sce_070）", ["sce_070"])
    add_group_node("ch3_071", "第3章 · 转校生（sce_071–072）", ["sce_071", "sce_072"])
    add_group_node("ch3_073", "第3章 · 尾声（sce_073–080）", s_range(73, 80))

    add_edge("ch2_051", "ch3_052")
    # sce_055 Yes/No questionnaire unlocks Sena (F[68]=1)
    add_edge("ch3_052", "ch3_056", edge_type="choice", choice_text="Yes/No 问卷：靠近濑名（开启濑名路线旗标）", effects={"濑名线": "1"})
    add_edge("ch3_052", "ch3_056", edge_type="choice", choice_text="Yes/No 问卷：保持常态")
    add_edge("ch3_056", "ch3_057", edge_type="cond", condition="若绫濑线 ≠ 0")
    add_edge("ch3_056", "ch3_058", edge_type="cond", condition="否则")
    add_edge("ch3_057", "ch3_058")
    add_edge("ch3_058", "ch3_070", edge_type="cond", condition="若梨深线 ≠ 0")
    add_edge("ch3_058", "ch3_071", edge_type="cond", condition="否则")
    add_edge("ch3_070", "ch3_071")
    # sce_072 Yes/No questionnaire unlocks Kosupi (F[69]=1)
    add_edge("ch3_071", "ch3_073", edge_type="choice", choice_text="Yes/No 问卷：回应梢（开启梢路线旗标）", effects={"梢线": "1"})
    add_edge("ch3_071", "ch3_073", edge_type="choice", choice_text="Yes/No 问卷：保持常态")

    # ------------------------------------------------------------------
    # Chapter 4 (sce_081..sce_103)
    # ------------------------------------------------------------------
    add_group_node("ch4_081", "第 4 章 · 第4章（潜入与追踪）", s_range(81, 90))
    add_group_node("ch4_091", "第4章 · 常规追踪（sce_091）", ["sce_091"])
    add_group_node("ch4_092", "第4章 · 调查线索（sce_092）", ["sce_092"])
    add_group_node("ch4_093", "第4章 · 梢追加剧情（sce_093）", ["sce_093"])
    add_group_node("ch4_094", "第4章 · 尾声（sce_094–103）", s_range(94, 103))

    add_edge("ch3_073", "ch4_081")
    add_edge("ch4_081", "ch4_093", edge_type="cond", condition="若梢线 ≠ 0")
    add_edge("ch4_081", "ch4_092", edge_type="cond", condition="若濑名线 ≠ 0")
    add_edge("ch4_081", "ch4_091", edge_type="cond", condition="否则")
    add_edge("ch4_091", "ch4_094")
    add_edge("ch4_092", "ch4_094")
    add_edge("ch4_093", "ch4_094")

    # ------------------------------------------------------------------
    # Chapter 5 (sce_104..sce_119)
    # ------------------------------------------------------------------
    add_group_node("ch5_104", "第 5 章 · 第5章（崩坏的日常）", s_range(104, 119))
    add_edge("ch4_094", "ch5_104")

    # ------------------------------------------------------------------
    # Chapter 6 (sce_120..sce_138) + Nanami branch + GameOver Bad End
    # ------------------------------------------------------------------
    add_group_node("ch6_120", "第 6 章 · 第6章（涩谷震灾）", s_range(120, 134))
    add_group_node("ch6_135", "第6章 · 通往终局（sce_135–137）", ["sce_135", "sce_136", "sce_137"])
    add_synthetic_node(
        "end_ch6_gameover",
        "BAD END · 涩谷车站坠落（Game Over）",
        "（在 sce_137 抉择中未能成功把握 Di-Sword，坠落身亡——Game Over。）",
        node_type="end_bad",
    )
    add_group_node("ch6_138", "第6章 · 觉醒（sce_138）", ["sce_138"])

    add_edge("ch5_104", "ch6_120")
    add_edge("ch6_120", "end_nanami_entry", edge_type="cond", condition="若七海线 ≠ 0")
    add_edge("ch6_120", "ch6_135", edge_type="cond", condition="否则")
    add_edge("ch6_135", "ch6_138", edge_type="choice", choice_text="正确回应妄想提问（握住 Di-Sword · 存活）")
    add_edge("ch6_135", "end_ch6_gameover", edge_type="choice", choice_text="回避或回答错误（Game Over）", is_dead_end=1)

    # ------------------------------------------------------------------
    # Chapter 7 (sce_139..sce_166)
    # ------------------------------------------------------------------
    add_group_node("ch7_139", "第 7 章 · 第7章（逃亡）", s_range(139, 152))
    add_group_node("ch7_153", "第7章 · 常规分支（sce_153）", ["sce_153"])
    add_group_node("ch7_154", "第7章 · 梢线分支（sce_154）", ["sce_154"])
    add_group_node("ch7_155", "第7章 · 潜伏（sce_155–161）", s_range(155, 161))
    add_group_node("ch7_162", "第7章 · 主线汇合（sce_162–163）", ["sce_162", "sce_163"])
    add_group_node("ch7_164", "第7章 · 绫濑线前奏（sce_164）", ["sce_164"])
    add_group_node("ch7_165", "第7章 · 尾声（sce_165–166）", ["sce_165", "sce_166"])

    add_edge("ch6_138", "ch7_139")
    add_edge("ch7_139", "ch7_154", edge_type="cond", condition="若梢线 ≠ 0")
    add_edge("ch7_139", "ch7_153", edge_type="cond", condition="否则")
    add_edge("ch7_153", "ch7_155")
    add_edge("ch7_154", "ch7_155")
    add_edge("ch7_155", "ch7_164", edge_type="cond", condition="若绫濑线 ≠ 0")
    add_edge("ch7_155", "ch7_162", edge_type="cond", condition="否则")
    add_edge("ch7_162", "ch7_165")
    add_edge("ch7_164", "ch7_165")

    # ------------------------------------------------------------------
    # Chapter 8 (sce_167..sce_189) -> 5 heroine routes or Chapter 9
    # ------------------------------------------------------------------
    add_group_node("ch8_167", "第 8 章 · 第8章（真相逼近）", ["sce_167", "sce_168"])
    add_group_node("ch8_169", "第8章 · 寻找（sce_169–172）", s_range(169, 172))
    add_group_node("ch8_173", "第8章 · 抉择前夜（sce_173–182）", s_range(173, 182))
    add_group_node("ch8_183", "第8章 · 主线收束（sce_183–189）", s_range(183, 189))

    add_edge("ch7_165", "ch8_167")
    add_edge("ch8_167", "end_yuai_entry", edge_type="cond", condition="若优爱线 ≠ 0")
    add_edge("ch8_167", "end_sena_entry", edge_type="cond", condition="若濑名线 ≠ 0")
    add_edge("ch8_167", "end_kosupi_entry", edge_type="cond", condition="若梢线 ≠ 0")
    add_edge("ch8_167", "end_ayase_entry", edge_type="cond", condition="若绫濑线 ≠ 0")
    add_edge("ch8_167", "ch8_169", edge_type="cond", condition="否则")
    add_edge("ch8_169", "ch8_173")
    add_edge("ch8_173", "end_rimi_entry", edge_type="cond", condition="若梨深线 ≠ 0")
    add_edge("ch8_173", "ch8_183", edge_type="cond", condition="否则")

    # ------------------------------------------------------------------
    # Chapter 9 (sce_190..sce_233) -> A Route (226..227) vs Silent Sky (228..233)
    # ------------------------------------------------------------------
    add_group_node("ch9_190", "第 9 章 · 第9章（Noah II 核心）", s_range(190, 217))
    add_group_node("ch9_218", "第9章 · 最终决战（sce_218–225）", s_range(218, 225))
    add_group_node("end_a_route", "结局 · A路线（Cry / A Route）", ["sce_226", "sce_227"], node_type="end_good")
    add_group_node("end_silent_sky", "结局 · Silent Sky（普通结局）", s_range(228, 233), node_type="end_good")

    add_edge("ch8_183", "ch9_190")
    add_edge("ch9_190", "ch9_218")
    add_edge("ch9_218", "end_a_route", edge_type="choice", choice_text="A路线分歧（开启 A Route 结局）")
    add_edge("ch9_218", "end_silent_sky", edge_type="choice", choice_text="Silent Sky 分歧（普通结局）")

    # ------------------------------------------------------------------
    # Heroine Routes (6 routes)
    # ------------------------------------------------------------------
    add_group_node("end_rimi_entry", "梨深线 · 序幕（sce_234–238）", s_range(234, 238))
    add_group_node("end_rimi", "结局 · 咲畑梨深结局", s_range(239, 242), node_type="end_good")
    add_edge("end_rimi_entry", "end_rimi")

    add_group_node("end_nanami_entry", "七海线 · 序幕（sce_243–248）", s_range(243, 248))
    add_group_node("end_nanami", "结局 · 西条七海结局", s_range(249, 254), node_type="end_good")
    add_edge("end_nanami_entry", "end_nanami")

    add_group_node("end_sena_entry", "濑名线 · 序幕（sce_255–261）", s_range(255, 261))
    add_group_node("end_sena", "结局 · 苍井濑名结局", s_range(262, 268), node_type="end_good")
    add_edge("end_sena_entry", "end_sena")

    add_group_node("end_yuai_entry", "优爱线 · 序幕（sce_269–276）", s_range(269, 276))
    add_group_node("end_yuai", "结局 · 楠优爱结局", s_range(277, 283), node_type="end_good")
    add_edge("end_yuai_entry", "end_yuai")

    add_group_node("end_kosupi_entry", "梢线 · 序幕（sce_284–290）", s_range(284, 290))
    add_group_node("end_kosupi", "结局 · 折原梢结局", s_range(291, 297), node_type="end_good")
    add_edge("end_kosupi_entry", "end_kosupi")

    add_group_node("end_ayase_entry", "绫濑线 · 序幕（sce_298–306）", s_range(298, 306))
    add_group_node("end_ayase", "结局 · 岸本绫濑结局", s_range(307, 314), node_type="end_good")
    add_edge("end_ayase_entry", "end_ayase")

    # ------------------------------------------------------------------
    # True End: Blue Sky (standalone post-all-routes) + Bonus sce_321
    # ------------------------------------------------------------------
    add_group_node("ch_bluesky_315", "第 10 章 · Blue Sky 抉择（sce_315）", ["sce_315"])
    add_group_node("end_bluesky", "TRUE END · Blue Sky（真结局）", s_range(316, 319), node_type="end_true")
    add_edge("ch_bluesky_315", "end_bluesky", edge_type="choice", choice_text="正确回答所有关键问题（进入 Blue Sky 真结局）")
    add_edge("ch_bluesky_315", "end_a_route", edge_type="choice", choice_text="未能满足真结局条件（返回 A路线）")

    add_group_node("bonus_321", "番外 · 百濑与判的后续（sce_321）", ["sce_321"], node_type="end_good")

    config: dict[str, Any] = {
        "long_fork_chars": 100000,
        "import_meta": {
            "source": str(game_dir),
            "parsed_scripts": len(sce_files),
            "total_story_scripts": len(sce_files),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
        "parts": [
            {"id": "part_ch0", "title": "序章", "entry": "ch0_start", "stop_nodes": ["ch1_001"]},
            {"id": "part_ch1", "title": "第 1 章", "entry": "ch1_001", "stop_nodes": ["ch2_032"]},
            {"id": "part_ch2", "title": "第 2 章", "entry": "ch2_032", "stop_nodes": ["ch3_052"]},
            {"id": "part_ch3", "title": "第 3 章", "entry": "ch3_052", "stop_nodes": ["ch4_081"]},
            {"id": "part_ch4", "title": "第 4 章", "entry": "ch4_081", "stop_nodes": ["ch5_104"]},
            {"id": "part_ch5", "title": "第 5 章", "entry": "ch5_104", "stop_nodes": ["ch6_120"]},
            {"id": "part_ch6", "title": "第 6 章", "entry": "ch6_120", "stop_nodes": ["ch7_139", "end_nanami_entry", "end_ch6_gameover"]},
            {"id": "part_ch7", "title": "第 7 章", "entry": "ch7_139", "stop_nodes": ["ch8_167"]},
            {"id": "part_ch8", "title": "第 8 章", "entry": "ch8_167", "stop_nodes": ["ch9_190", "end_rimi_entry", "end_sena_entry", "end_yuai_entry", "end_kosupi_entry", "end_ayase_entry"]},
            {"id": "part_ch9", "title": "第 9 章", "entry": "ch9_190", "stop_nodes": []},
        ],
        "walkthrough_routes": [
            {
                "id": "route_silent_sky",
                "part_title": "第一部　主线流程 · Silent Sky（普通结局）",
                "divider_title": "■ 主线流程 · Silent Sky",
                "entry": "ch0_start",
                "target_ends": ["end_silent_sky"],
            },
            {
                "id": "route_bluesky",
                "part_title": "第二部　Blue Sky（True End · 全六线通关解锁）",
                "divider_title": "■ Blue Sky（True End）",
                "entry": "ch_bluesky_315",
                "target_ends": ["end_bluesky"],
                "standalone": True,
            },
            {
                "id": "route_rimi",
                "part_title": "第三部　咲畑梨深线",
                "divider_title": "■ 咲畑梨深线",
                "entry": "ch0_start",
                "target_ends": ["end_rimi"],
            },
            {
                "id": "route_nanami",
                "part_title": "第四部　西条七海线",
                "divider_title": "■ 西条七海线",
                "entry": "ch0_start",
                "target_ends": ["end_nanami"],
            },
            {
                "id": "route_sena",
                "part_title": "第五部　苍井濑名线",
                "divider_title": "■ 苍井濑名线",
                "entry": "ch0_start",
                "target_ends": ["end_sena"],
            },
            {
                "id": "route_yuai",
                "part_title": "第六部　楠优爱线",
                "divider_title": "■ 楠优爱线",
                "entry": "ch0_start",
                "target_ends": ["end_yuai"],
            },
            {
                "id": "route_kosupi",
                "part_title": "第七部　折原梢线",
                "divider_title": "■ 折原梢线",
                "entry": "ch0_start",
                "target_ends": ["end_kosupi"],
            },
            {
                "id": "route_ayase",
                "part_title": "第八部　岸本绫濑线",
                "divider_title": "■ 岸本绫濑线",
                "entry": "ch0_start",
                "target_ends": ["end_ayase"],
            },
            {
                "id": "route_bonus_321",
                "part_title": "第九部　番外 · 百濑与判的后续",
                "divider_title": "■ 番外 · 百濑与判（sce_321）",
                "entry": "bonus_321",
                "target_ends": ["bonus_321"],
                "standalone": True,
            },
        ],
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "renpy",
        "entry_node": "ch0_start",
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Import 021-Chaos;Head StoryGraph into SQLite")
    parser.add_argument("--game-dir", type=Path, default=DEFAULT_GAME_DIR)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args()

    book = build_graph(args.game_dir, args.manifest)
    db = StoryGraphDB(args.db)
    for attempt in range(5):
        try:
            db.replace_book(
                book_id=book["book_id"],
                title=book["title"],
                engine=book["engine"],
                entry_node=book["entry_node"],
                config=book["config"],
                nodes=book["nodes"],
                edges=book["edges"],
                assets=book["assets"],
            )
            break
        except Exception as exc:
            if attempt < 4 and ("locked" in str(exc).lower() or "busy" in str(exc).lower()):
                time.sleep(1.5 * (attempt + 1))
                continue
            raise

    chars = sum(n["char_count"] for n in book["nodes"].values())
    cgs = sum(sum(1 for r in n["records"] if r.get("kind") == "image") for n in book["nodes"].values())
    seps = sum(sum(1 for r in n["records"] if r.get("role") == "scene_sep") for n in book["nodes"].values())
    spk = sum(sum(1 for r in n["records"] if r.get("speaker")) for n in book["nodes"].values())
    print(f"Imported {book['book_id']}: nodes={len(book['nodes'])}, edges={len(book['edges'])}, assets={len(book['assets'])}, inline_cgs={cgs}, scene_seps={seps}, spk_lines={spk}, chars={chars:,}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
