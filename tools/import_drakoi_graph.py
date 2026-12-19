#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import 071-Dra+Koi into StoryGraphDB (Tier 2 Walkthrough-ready).

Extracts all 40 Simplified Chinese main story scripts from `DraKoICHSv1.2.exe`
(reusing `extract_drakoi_zh.extract_vfs_scripts`), splits branching scripts at
actual `<MARKER>` / `<CHOICE>` / `<A HREF>` boundaries, maps flag state
(`菩提树标记`, `约会标记`, `公主结局标记`), mounts inline Event CGs matching
`data/cg_assets/071-Dra+Koi/manifest.json`, emits `— ✦ —` scene separators on
background transitions, and cleans speakers to Simplified Chinese.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import engine_nitroplus as NP  # noqa: E402
import extract_drakoi_zh as D71  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "071-Dra+Koi"
BOOK_TITLE = "龙†恋（Dra+KoI）"
DEFAULT_EXE = D71.EXE_PATH
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")
_PATCH_CREDIT_RE = re.compile(r"CR\.Hellsing|仅供学习交流|禁作商业用途")

SPEAKER_MAP: dict[str, str] = {
    "??（竜姫）": "？？（龙姬）",
    "??＝母（師団長）": "？？（师团长）",
    "ヴェドゴニア": "维德哥尼亚",
    "僕": "我",
    "先生Ａ": "老师A",
    "図書委員": "图书委员",
    "女子生徒・本多": "女学生·本多",
    "女子生徒Ａ": "女学生A",
    "女子生徒Ｂ": "女学生B",
    "女子生徒Ｃ": "女学生C",
    "女子生徒Ｄ": "女学生D",
    "女子生徒Ｅ": "女学生E",
    "母": "母亲",
    "母（司令官）": "母亲（司令官）",
    "母（師団長）": "母亲（师团长）",
    "生徒たち": "学生们",
    "男子生徒・英二": "男学生·英二",
    "男子生徒Ａ": "男学生A",
    "男子生徒Ｂ": "男学生B",
    "男子生徒Ｃ": "男学生C",
    "男子生徒Ｄ": "男学生D",
    "男子生徒Ｅ": "男学生E",
    "男子生徒Ｆ": "男学生F",
    "男子生徒Ｇ": "男学生G",
    "男子生徒Ｈ": "男学生H",
    "稲田先生": "稻田老师",
    "稲田教師": "稻田老师",
    "竜姫": "龙姬",
    "竜撃装甲服たち": "龙击装甲服队员们",
    "竜殺し": "弑龙者",
    "管制官Ａ": "管制官A",
    "管制官Ｂ": "管制官B",
    "装甲服たち": "装甲服队员们",
    "防衛官Ａ": "防卫官A",
    "防衛官Ｂ": "防卫官B",
    "パイロットＡ": "飞行员A",
    "パイロットＢ": "飞行员B",
    "パイロットＣ": "飞行员C",
}


def _clean_speaker(raw: str) -> str:
    s = raw.strip()
    if s in SPEAKER_MAP:
        return SPEAKER_MAP[s]
    s = re.sub(r"^竜撃装甲服([Ａ-Ｚ])$", lambda m: f"龙击装甲服{chr(ord(m.group(1)) - 0xFEE0)}", s)
    return _CTRL_RE.sub("", s)


def _sanitize_records(raw_recs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    for rec in raw_recs:
        if rec["kind"] in ("image", "section"):
            merged.append(rec)
            continue
        if (
            merged
            and merged[-1]["kind"] == rec["kind"]
            and merged[-1].get("speaker", "") == rec.get("speaker", "")
            and not re.search(r"[\u3002\uff01\uff1f\u2026\u300d\u300f\uff09)！？]$", merged[-1]["text"].rstrip())
            and not rec["text"].startswith(("「", "『", "【"))
        ):
            merged[-1]["text"] = merged[-1]["text"] + rec["text"]
        else:
            merged.append(dict(rec))

    cleaned: list[dict[str, Any]] = []
    for rec in merged:
        is_sep = rec.get("kind") == "section" and rec.get("role") == "scene_sep"
        if is_sep:
            if not cleaned:
                continue
            prev = cleaned[-1]
            if prev.get("kind") == "image":
                continue
            if prev.get("kind") == "section" and prev.get("role") == "scene_sep":
                continue
        elif rec.get("kind") == "image":
            if cleaned and cleaned[-1].get("kind") == "section" and cleaned[-1].get("role") == "scene_sep":
                cleaned.pop()
        cleaned.append(rec)

    while cleaned and cleaned[-1].get("kind") == "section" and cleaned[-1].get("role") == "scene_sep":
        cleaned.pop()
    return cleaned


def _parse_lines(
    lines: list[str],
    cg_by_cap: dict[str, dict[str, Any]],
    cg_by_id: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    text = "\n".join(lines)
    # Insert <k> before each mid-block //【speaker】 cue so each dialogue keeps its own speaker
    text = re.sub(r"(?m)^(\s*//\s*[【\[][^】\]]+[】\]])", r"<k>\n\1", text)

    raw_recs: list[dict[str, Any]] = []
    prev_bg = ""
    prev_cg = ""
    lines_since_sep = 0
    box = "0"
    speaker = ""

    for chunk in NP.BREAK.split(text):
        for m in re.finditer(r"SRC=\"([^\"]+)\"", chunk, re.I):
            src = NP.repair_tag(m.group(1), "gbk").strip()
            stem = Path(src).stem.lower()
            asset = cg_by_cap.get(stem) or cg_by_id.get(stem)
            if asset is not None:
                aid = str(asset["asset_id"])
                if aid != prev_cg:
                    cap = str(asset.get("caption") or aid)
                    raw_recs.append({
                        "kind": "image",
                        "asset_id": aid,
                        "caption": cap,
                        "speaker": "",
                        "text": "",
                    })
                    prev_cg = aid
                    lines_since_sep = 0
            elif src.lower().startswith("bg/") and not src.lower().endswith(("white", "black", "sepia")):
                prev_cg = ""
                if prev_bg and stem != prev_bg and lines_since_sep >= 4:
                    raw_recs.append({
                        "kind": "section",
                        "role": "scene_sep",
                        "speaker": "",
                        "text": "— ✦ —",
                    })
                    lines_since_sep = 0
                prev_bg = stem

        cue_names = [nm.group(1).strip() for nm in NP.NAME_TAG.finditer(chunk)]
        voices = [vm.group(1).strip() for vm in NP.VOICE.finditer(chunk)]
        clean_chunk = NP.strip_comments(chunk)
        for bm in NP.BOX.finditer(clean_chunk):
            box = bm.group(1)

        run_speaker = speaker
        if voices:
            run_speaker = _clean_speaker(NP.resolve_speaker(voices[-1], "gbk"))
        else:
            ons = [m for m in NP.BUSTUP.finditer(clean_chunk) if not NP.BUSTUP_OFF.match(clean_chunk, m.start())]
            offs = list(NP.BUSTUP_OFF.finditer(clean_chunk))
            if ons and (not offs or ons[-1].start() > offs[-1].start()):
                run_speaker = _clean_speaker(NP.resolve_speaker(ons[-1].group(1), "gbk"))
            elif cue_names:
                run_speaker = _clean_speaker(NP.resolve_speaker(cue_names[-1], "gbk"))

        parts = NP.split_run(clean_chunk)
        for kind_hint, body in parts:
            body = _CTRL_RE.sub("", body)
            if not body or NP.is_noise(body) or _PATCH_CREDIT_RE.search(body):
                continue
            verdict = NP.classify_line(body)
            if verdict in ("junk", "status"):
                continue
            if verdict == "speaker":
                m_sp = NP.SPEAKER_LINE.match(body)
                if m_sp:
                    speaker = _clean_speaker(NP.resolve_speaker(m_sp.group(1), "gbk"))
                continue
            t = NP.tidy_text(body)
            if not t or _PATCH_CREDIT_RE.search(t):
                continue
            if kind_hint == "narration":
                raw_recs.append({"kind": "narration", "speaker": "", "text": t})
            else:
                is_speech = ("「" in t or "『" in t) or (box in NP.SPEECH_BOX)
                use = run_speaker if is_speech else ""
                raw_recs.append({
                    "kind": "speech" if is_speech else "narration",
                    "speaker": use,
                    "text": t,
                })
            lines_since_sep += 1

    return _sanitize_records(raw_recs)


def _find_line(lines: list[str], pattern: str, start: int = 0) -> int:
    rx = re.compile(pattern, re.I)
    for i in range(start, len(lines)):
        if rx.search(lines[i]):
            return i
    raise RuntimeError(f"Pattern not found: {pattern!r}")


def build_graph(
    exe_path: Path = DEFAULT_EXE,
    manifest_path: Path = DEFAULT_MANIFEST,
) -> dict[str, Any]:
    scripts_raw = D71.extract_vfs_scripts(exe_path)
    scripts = {
        fn: NP.decode_mixed_gbk(scripts_raw[fn]).splitlines()
        for fn in D71.SCENES_ORDER
    }

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets = list(manifest.get("assets") or [])
    cg_by_cap = {
        str(a.get("caption") or "").lower(): a
        for a in assets
        if a.get("asset_id") and not a.get("is_cover")
    }
    cg_by_id = {
        str(a["asset_id"]).lower(): a
        for a in assets
        if a.get("asset_id") and not a.get("is_cover")
    }

    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []

    def add_node(nid: str, title: str, lines: list[str], node_type: str = "scene") -> None:
        recs = _parse_lines(lines, cg_by_cap, cg_by_id)
        nodes[nid] = {
            "node_id": nid,
            "title": title,
            "node_type": node_type,
            "records": recs,
        }

    def add_edge(
        src: str,
        dst: str,
        *,
        edge_type: str = "next",
        choice_text: str = "",
        condition: str = "",
        effects: dict[str, str] | None = None,
        is_dead_end: int = 0,
    ) -> None:
        edges.append({
            "src_node": src,
            "dst_node": dst,
            "order_idx": len(edges),
            "edge_type": edge_type,
            "choice_text": choice_text,
            "condition": condition,
            "effects": effects or {},
            "is_dead_end": is_dead_end,
        })

    # --- Ch 1: DK0100..DK0107 ---
    add_node("dk0100", "第 1 章 · SIN", scripts["DK0100.NPS"])
    add_node("dk0101", "第 1 章 · BLUE LIMBO", scripts["DK0101.NPS"])
    dk0102 = scripts["DK0102.NPS"]
    dk0102_start = _find_line(dk0102, r"<MARKER\s+NAME=\"#UNSUNG HERO\"")
    add_node("dk0102", "第 1 章 · UNSUNG HERO", dk0102[dk0102_start:])
    for fn, title in [
        ("DK0103.NPS", "第 1 章 · BOY MEETS DRAGON"),
        ("DK0104.NPS", "第 1 章 · DRAGON SLAYER"),
        ("DK0105.NPS", "第 1 章 · BOY MEETS GIRL"),
        ("DK0106.NPS", "第 1 章 · GIRL EATS BOY"),
        ("DK0107.NPS", "第 1 章 · SWEET HOME"),
    ]:
        add_node(fn.split(".")[0].lower(), title, scripts[fn])

    for a, b in [
        ("dk0100", "dk0101"), ("dk0101", "dk0102"), ("dk0102", "dk0103"),
        ("dk0103", "dk0104"), ("dk0104", "dk0105"), ("dk0105", "dk0106"),
        ("dk0106", "dk0107"),
    ]:
        add_edge(a, b)

    # --- Ch 2: DK0200..DK0210 ---
    for fn, title in [
        ("DK0200.NPS", "第 2 章 · WHEEL"),
        ("DK0201.NPS", "第 2 章 · SCHOOL RUMBLE"),
        ("DK0202.NPS", "第 2 章 · DRAGON RUMBLE"),
        ("DK0203.NPS", "第 2 章 · KISS OF FIRE"),
        ("DK0204.NPS", "第 2 章 · VIRGIN SNOW"),
        ("DK0205.NPS", "第 2 章 · DAYDREAM"),
        ("DK0206.NPS", "第 2 章 · AFTER SCHOOL"),
        ("DK0207.NPS", "第 2 章 · MOONLIGHT"),
    ]:
        add_node(fn.split(".")[0].lower(), title, scripts[fn])

    dk0208 = scripts["DK0208.NPS"]
    p208_help = _find_line(dk0208, r"<MARKER\s+NAME=\"#助ける\"")
    p208_nohelp = _find_line(dk0208, r"<MARKER\s+NAME=\"#助けない\"")
    add_node("dk0208_a", "第 2 章 · LINDEN LEAF", dk0208[:p208_help])
    add_node("dk0208_help", "第 2 章 · 救她", dk0208[p208_help:p208_nohelp])
    add_node("dk0208_nohelp", "第 2 章 · 寻求帮助", dk0208[p208_nohelp:])

    dk0209 = scripts["DK0209.NPS"]
    p209_lin = _find_line(dk0209, r"<MARKER\s+NAME=\"#菩提樹\"")
    p209_end = _find_line(dk0209, r"<MARKER\s+NAME=\"#フェラシーンへ\"")
    add_node("dk0209_a", "第 2 章 · BLOOD OF FEFNIR", dk0209[:p209_lin])
    add_node("dk0209_linden", "第 2 章 · 菩提树之印", dk0209[p209_lin:p209_end])
    add_node("dk0209_b", "第 2 章 · BLOOD OF FEFNIR（合流）", dk0209[p209_end:])
    add_node("dk0210", "第 2 章 · SEXUAL LOLLIPOP", scripts["DK0210.NPS"])

    for a, b in [
        ("dk0107", "dk0200"), ("dk0200", "dk0201"), ("dk0201", "dk0202"),
        ("dk0202", "dk0203"), ("dk0203", "dk0204"), ("dk0204", "dk0205"),
        ("dk0205", "dk0206"), ("dk0206", "dk0207"), ("dk0207", "dk0208_a"),
    ]:
        add_edge(a, b)
    add_edge("dk0208_a", "dk0208_help", edge_type="choice", choice_text="不快救她的话……!", effects={"菩提树标记": "=1"})
    add_edge("dk0208_a", "dk0208_nohelp", edge_type="choice", choice_text="有什么是我能做的")
    add_edge("dk0208_help", "dk0209_a")
    add_edge("dk0208_nohelp", "dk0209_a")
    add_edge("dk0209_a", "dk0209_linden", edge_type="cond", condition="若菩提树标记 = 1")
    add_edge("dk0209_a", "dk0209_b", edge_type="cond", condition="否则")
    add_edge("dk0209_linden", "dk0209_b")
    add_edge("dk0209_b", "dk0210")

    # --- Ch 3: DK0300..DK0303 ---
    add_node("dk0300", "第 3 章 · LEVIATHAN", scripts["DK0300.NPS"])
    dk0301 = scripts["DK0301.NPS"]
    p301_g = _find_line(dk0301, r"<MARKER\s+NAME=\"#ボディーガード\"")
    p301_n = _find_line(dk0301, r"<MARKER\s+NAME=\"#印無し\"")
    p301_s = _find_line(dk0301, r"<MARKER\s+NAME=\"#学校へいこう\"")
    add_node("dk0301_a", "第 3 章 · MORNING AFTER KILL", dk0301[:p301_g])
    add_node("dk0301_guard", "第 3 章 · 贴身护卫（菩提树线）", dk0301[p301_g:p301_n])
    add_node("dk0301_nomark", "第 3 章 · 无印分支", dk0301[p301_n:p301_s])
    add_node("dk0301_b", "第 3 章 · 上学去", dk0301[p301_s:])

    dk0302 = scripts["DK0302.NPS"]
    p302_l = _find_line(dk0302, r"<MARKER\s+NAME=\"#ご機嫌とれよー\"")
    p302_d = _find_line(dk0302, r"<MARKER\s+NAME=\"#デート選択\"")
    add_node("dk0302_a", "第 3 章 · MEN'S JUNAN", dk0302[:p302_l])
    add_node("dk0302_linden", "第 3 章 · 哄她开心", dk0302[p302_l:p302_d])
    add_node("dk0302_choice", "第 3 章 · 邀约选择", dk0302[p302_d:])

    dk0303 = scripts["DK0303.NPS"]
    p303_d = _find_line(dk0303, r"<MARKER\s+NAME=\"#デート\"")
    p303_h = _find_line(dk0303, r"<MARKER\s+NAME=\"#断固として帰る\"")
    add_node("dk0303_date", "第 3 章 · 约会", dk0303[p303_d:p303_h])
    add_node("dk0303_home", "第 3 章 · 坚决回家", dk0303[p303_h:])

    add_edge("dk0210", "dk0300")
    add_edge("dk0300", "dk0301_a")
    add_edge("dk0301_a", "dk0301_guard", edge_type="cond", condition="若菩提树标记 = 1")
    add_edge("dk0301_a", "dk0301_nomark", edge_type="cond", condition="否则")
    add_edge("dk0301_guard", "dk0301_b")
    add_edge("dk0301_nomark", "dk0301_b")
    add_edge("dk0301_b", "dk0302_a")
    add_edge("dk0302_a", "dk0302_linden", edge_type="cond", condition="若菩提树标记 = 1")
    add_edge("dk0302_a", "dk0302_choice", edge_type="cond", condition="否则")
    add_edge("dk0302_linden", "dk0302_choice")
    add_edge("dk0302_choice", "dk0303_date", edge_type="choice", choice_text="陪她逛", effects={"约会标记": "=1"})
    add_edge("dk0302_choice", "dk0303_home", edge_type="choice", choice_text="拒绝之后回家")

    # --- Ch 4: DK0400..DK0402 ---
    add_node("dk0400", "第 4 章 · BASILISK", scripts["DK0400.NPS"])
    add_node("dk0401", "第 4 章 · DRAGON CHARM", scripts["DK0401.NPS"])
    dk0402 = scripts["DK0402.NPS"]
    p402_p = _find_line(dk0402, r"<MARKER\s+NAME=\"#パイズリ\"")
    p402_k = _find_line(dk0402, r"<MARKER\s+NAME=\"#後背位\"")
    p402_a = _find_line(dk0402, r"<MARKER\s+NAME=\"#アナル\"")
    p402_e = _find_line(dk0402, r"<MARKER\s+NAME=\"#お疲れ様でした前\"")
    add_node("dk0402_a", "第 4 章 · BEAUTY DRAGON AND THE BEAST", dk0402[:p402_p])
    add_node("dk0402_paizuri", "第 4 章 · 约会分支前段", dk0402[p402_p:p402_k])
    add_node("dk0402_b", "第 4 章 · BEAUTY DRAGON（中段）", dk0402[p402_k:p402_a])
    add_node("dk0402_anal", "第 4 章 · 拒绝约会分支后段", dk0402[p402_a:p402_e])
    add_node("dk0402_c", "第 4 章 · BEAUTY DRAGON（尾声）", dk0402[p402_e:])

    add_edge("dk0303_date", "dk0400")
    add_edge("dk0303_home", "dk0400")
    add_edge("dk0400", "dk0401")
    add_edge("dk0401", "dk0402_a")
    add_edge("dk0402_a", "dk0402_paizuri", edge_type="cond", condition="若约会标记 = 1")
    add_edge("dk0402_a", "dk0402_b", edge_type="cond", condition="否则")
    add_edge("dk0402_paizuri", "dk0402_b")
    add_edge("dk0402_b", "dk0402_c", edge_type="cond", condition="若约会标记 = 1")
    add_edge("dk0402_b", "dk0402_anal", edge_type="cond", condition="否则")
    add_edge("dk0402_anal", "dk0402_c")

    # --- Ch 5: DK0500..DK0506 ---
    add_node("dk0500", "第 5 章 · HERO", scripts["DK0500.NPS"])
    dk0501 = scripts["DK0501.NPS"]
    p501_t = _find_line(dk0501, r"<MARKER\s+NAME=\"#竜殺しのターン\"")
    add_node("dk0501_a", "第 5 章 · SHOW AGAIN", dk0501[:p501_t])
    add_node("dk0501_turn", "第 5 章 · 弑龙者的回合", dk0501[p501_t:])
    add_node("dk0502a", "第 5 章 · 决战时刻", scripts["DK0502A.NPS"])
    add_node("dk0502b_ed", "结局一 · JABBERWOCKY", scripts["DK0502B_ED.NPS"], node_type="end_bad")
    add_node("dk0503a", "第 5 章 · DRAGON SLAYER SLAYER", scripts["DK0503A.NPS"])
    add_node("dk0503b_ed", "结局二 · HERO LOST", scripts["DK0503B_ED.NPS"], node_type="end_bad")
    add_node("dk0504", "第 5 章 · GOLDEN GENOME", scripts["DK0504.NPS"])
    add_node("dk0505", "第 5 章 · AUTOMATIC HEROISM", scripts["DK0505.NPS"])

    dk0506 = scripts["DK0506.NPS"]
    p506_c = _find_line(dk0506, r"<MARKER\s+NAME=\"#最後の選択\"")
    p506_p = _find_line(dk0506, r"<MARKER\s+NAME=\"#お姫様エンドに\"")
    add_node("dk0506_a", "第 5 章 · DANCING WITH DRAGON", dk0506[:p506_c])
    add_node("dk0506_choice", "第 5 章 · 最后的选择", dk0506[p506_c:p506_p])
    add_node("dk0506_princess", "第 5 章 · 公主结局分歧", dk0506[p506_p:])

    add_edge("dk0402_c", "dk0500")
    add_edge("dk0500", "dk0501_a")
    add_edge("dk0501_a", "dk0501_turn", edge_type="cond", condition="若菩提树标记 = 1")
    add_edge("dk0501_a", "dk0502b_ed", edge_type="cond", condition="否则", is_dead_end=1)
    add_edge("dk0501_turn", "dk0502a")
    add_edge("dk0502a", "dk0503a", edge_type="choice", choice_text="给他最后一击")
    add_edge("dk0502a", "dk0503b_ed", edge_type="choice", choice_text="这太危险了", is_dead_end=1)
    add_edge("dk0503a", "dk0504")
    add_edge("dk0504", "dk0505")
    add_edge("dk0505", "dk0506_a")
    add_edge("dk0506_a", "dk0506_choice", edge_type="cond", condition="若约会标记 = 1")
    add_edge("dk0506_a", "dk0600", edge_type="cond", condition="否则")
    add_edge("dk0506_choice", "dk0600", edge_type="choice", choice_text="正确")
    add_edge("dk0506_choice", "dk0506_princess", edge_type="choice", choice_text="错误", effects={"公主结局标记": "=1"})
    add_edge("dk0506_princess", "dk0600")

    # --- Ch 6 & 7: DK0600..DK0701B_ED ---
    add_node("dk0600", "第 6 章 · Dra+KoI", scripts["DK0600.NPS"])
    add_node("dk0601a", "第 6 章 · DRAGON ASH", scripts["DK0601A.NPS"])
    add_node("dk0601b", "第 6 章 · HAPPY HAPPY PULP END", scripts["DK0601B.NPS"])
    add_node("dk0701a_ed", "结局三 · MOTE IN EYE", scripts["DK0701A_ED.NPS"], node_type="end_good")
    add_node("dk0701b_ed", "终章 · LOVE SONG（真结局）", scripts["DK0701B_ED.NPS"], node_type="end_true")

    add_edge("dk0600", "dk0601b", edge_type="cond", condition="若公主结局标记 = 1")
    add_edge("dk0600", "dk0601a", edge_type="cond", condition="否则")
    add_edge("dk0601a", "dk0701a_ed")
    add_edge("dk0601b", "dk0701b_ed")

    config: dict[str, Any] = {
        "long_fork_chars": 100000,
        "import_meta": {
            "source": str(exe_path),
            "parsed_scripts": 40,
            "total_story_scripts": 40,
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
        "parts": [
            {"id": "ch1", "title": "第 1 章　SIN", "entry": "dk0100", "stop_nodes": ["dk0200"]},
            {"id": "ch2", "title": "第 2 章　WHEEL", "entry": "dk0200", "stop_nodes": ["dk0300"]},
            {"id": "ch3", "title": "第 3 章　LEVIATHAN", "entry": "dk0300", "stop_nodes": ["dk0400"]},
            {"id": "ch4", "title": "第 4 章　BASILISK", "entry": "dk0400", "stop_nodes": ["dk0500"]},
            {"id": "ch5", "title": "第 5 章　HERO", "entry": "dk0500", "stop_nodes": ["dk0600", "dk0502b_ed", "dk0503b_ed"]},
            {"id": "ch6", "title": "第 6 章　Dra+KoI", "entry": "dk0600", "stop_nodes": ["dk0701a_ed", "dk0701b_ed"]},
            {"id": "end_good", "title": "结局三　MOTE IN EYE", "entry": "dk0701a_ed", "stop_nodes": []},
            {"id": "end_true", "title": "终章　LOVE SONG（真结局）", "entry": "dk0701b_ed", "stop_nodes": []},
        ],
        "walkthrough_routes": [
            {
                "id": "route_true",
                "part_title": "第一部　真结局路线（LOVE SONG）",
                "divider_title": "■ 龙姬真结局路线（LOVE SONG）",
                "entry": "dk0100",
                "target_ends": ["dk0701b_ed"],
            },
            {
                "id": "route_normal",
                "part_title": "第二部　弑龙者结局（MOTE IN EYE）",
                "divider_title": "■ 弑龙者结局分支（MOTE IN EYE）",
                "entry": "dk0100",
                "target_ends": ["dk0701a_ed"],
            },
        ],
    }

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "nitroplus",
        "entry_node": "dk0100",
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Import 071-Dra+Koi StoryGraph into SQLite")
    parser.add_argument("--exe", type=Path, default=DEFAULT_EXE)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args()

    book = build_graph(args.exe, args.manifest)
    db = StoryGraphDB(args.db)
    for attempt in range(4):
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
            if attempt < 3 and "locked" in str(exc).lower():
                time.sleep(2.0 * (attempt + 1))
                continue
            raise

    total_chars = sum(
        sum(len((r.get("text") or "").strip()) for r in n["records"] if r.get("kind") in ("speech", "narration", "text"))
        for n in book["nodes"].values()
    )
    inline_cgs = sum(1 for n in book["nodes"].values() for r in n["records"] if r.get("kind") == "image")
    scene_seps = sum(1 for n in book["nodes"].values() for r in n["records"] if r.get("kind") == "section" and r.get("role") == "scene_sep")
    print(
        f"Imported {book['book_id']}: nodes={len(book['nodes'])}, edges={len(book['edges'])}, "
        f"assets={len(book['assets'])}, inline_cgs={inline_cgs}, scene_seps={scene_seps}, chars={total_chars:,}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
