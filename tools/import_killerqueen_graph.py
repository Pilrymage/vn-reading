#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import 054-Killer Queen (Secret Game -KILLER QUEEN-) into StoryGraphDB (Tier 2).

Parses `nscript.dat` directly into the 5 episodes + bonus extra:
  - Episode 1: 咲实编 (KQA0101..KQA0405, end_good)
  - Episode 2: 丽佳编 (KQB0101..KQB0311, end_good)
  - Episode 3-1: 渚编 (KQC0101..KQC0203 -> csel「一个人去确认」-> KQC1..KQC0308, end_good)
  - Episode 3-2: 卡琳编 (KQC0203 -> csel「大家一起去确认」-> KQC2_0201..KQC2_0307, end_good)
  - Episode 4: 总结编 (KQD0101..KQD0311, end_true)
  - Extra: おまけ座谈会 & NG 语音 (OMAKE -> NGVOICE, end_good, standalone)

Mounts inline Event CGs matching `data/cg_assets/054-Killer Queen/manifest.json`,
emits `— ✦ —` scene separators at genuine BG transitions, strips inline
NScripter markup (`#RRGGBB`, `!d1000`, clickstr-suppressor `_`), and
assigns L1 day headings (`第N日·...`) and clean speaker attributions.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import engine_nscripter as NS  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "054-Killer Queen"
BOOK_TITLE = "Secret Game -KILLER QUEEN-"
DEFAULT_SCRIPT_PATH = Path(
    r"F:\Galgame\_extract\054-Killer Queen\Secret Game -KILLER QUEEN-\nscript.dat"
)
DEFAULT_MANIFEST_PATH = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

_KQ_SCENE_RE = re.compile(r"^KQ([A-D])(\d\d)(\d\d)$")
_KARIN_MARK_RE = re.compile(r"^;●\s*卡琳(\d\d)(\d\d)\s*$")
_MEMO_LABEL_RE = re.compile(r"^memo\d+$")
_LABEL_LINE_RE = re.compile(r"^\*([A-Za-z0-9_]+)\s*$")

_CG_MARKER_RE = re.compile(r"^<<KQ_CG:([A-Za-z0-9_.-]+)>>$")
_BG_MARKER_RE = re.compile(r"^<<KQ_BG:([A-Za-z0-9_.-]+)>>$")

_BG_FADE_STEMS = frozenset({"kuro", "shiro", "aka"})

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")
_HEX_COLOR_RE = re.compile(r"#[0-9A-Fa-f]{6}")
_BANG_CMD_RE = re.compile(r"![a-zA-Z]+\d*")
_CLICKSTR_UNDERSCORE_RE = re.compile(r"_(?=[。、？！…」』\s]|$)")

EPILOGUE_TITLES: dict[str, tuple[str, str]] = {
    "KQA0405": ("end_good", "咲实编 Epilogue"),
    "KQB0311": ("end_good", "丽佳编 Epilogue·生还"),
    "KQC0308": ("end_good", "渚编 Epilogue·最终章"),
    "KQC2_0307": ("end_good", "卡琳编 Epilogue·最后的结局"),
    "KQD0311": ("end_true", "总结编 True End·春之再会"),
    "NGVOICE": ("end_good", "附录·NG 语音集"),
}


def _load_manifest_assets(manifest_path: Path) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    doc = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets: list[dict[str, Any]] = list(doc.get("assets") or [])
    by_id: dict[str, dict[str, Any]] = {}
    for a in assets:
        aid = str(a.get("asset_id") or "").strip().lower()
        if aid and not a.get("is_cover"):
            by_id[aid] = a
    return assets, by_id


def _normalize_bg_group(stem: str) -> str:
    """Normalize lighting/variant suffixes so same-room lighting changes don't spam scene_sep."""
    low = stem.lower()
    m = re.match(r"^(bg\d+|etc\d+|omake\d+|pda\d+)", low)
    return m.group(1) if m else low


def _preprocess_lines(lines: list[str], cg_by_id: dict[str, dict[str, Any]]) -> str:
    """Replace CG/BG display commands with markers before calling NS.parse_script."""
    out: list[str] = []
    for raw in lines:
        ls = raw.strip()
        if ls.startswith(";"):
            continue
        # Match bg "cg/..." or bg "bg/..."
        m_bg = re.match(r'^bg\s+"([^"]+)"', ls, re.I)
        if m_bg:
            p = m_bg.group(1).replace("\\", "/").lstrip("/").lower()
            stem = p.rsplit("/", 1)[-1].rsplit(".", 1)[0]
            if p.startswith("cg/") and stem in cg_by_id:
                out.append(f"<<KQ_CG:{stem}>>")
                continue
            if p.startswith("bg/") and stem not in _BG_FADE_STEMS:
                out.append(f"<<KQ_BG:{_normalize_bg_group(stem)}>>")
                continue

        # Match lsp/lsp2/lsp2add referencing cg/<stem>.bmp
        if "cg/" in ls.lower():
            m_cg_lsp = re.search(r'"[^"]*cg/([^"/]+)\.(?:bmp|jpg|png)"', ls, re.I)
            if m_cg_lsp:
                stem = m_cg_lsp.group(1).lower()
                if stem in cg_by_id:
                    out.append(f"<<KQ_CG:{stem}>>")
                    continue

        out.append(raw)
    return "\n".join(out)


def _clean_prose_text(text: str) -> str:
    text = _HEX_COLOR_RE.sub("", text)
    text = _BANG_CMD_RE.sub("", text)
    text = _CLICKSTR_UNDERSCORE_RE.sub("", text)
    text = _CTRL_RE.sub("", text)
    return text.strip()


def _build_node_records(
    lines: list[str],
    cg_by_id: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    preprocessed = _preprocess_lines(lines, cg_by_id)
    parsed = NS.split_bracket_speakers(NS.parse_script(preprocessed))

    out: list[dict[str, Any]] = []
    prev_bg: str | None = None
    prose_since_sep = 0
    pending_sep = False
    last_cg_id: str | None = None

    for r in parsed:
        kind = r.get("kind") or "text"
        if kind in ("pagebreak", "choice"):
            continue
        txt = (r.get("text") or "").strip()
        if not txt:
            continue

        m_bg = _BG_MARKER_RE.match(txt)
        if m_bg:
            bg_grp = m_bg.group(1)
            if prev_bg is not None:
                if bg_grp != prev_bg and prose_since_sep >= 3:
                    pending_sep = True
            elif prose_since_sep >= 5:
                pending_sep = True
            prev_bg = bg_grp
            continue

        m_cg = _CG_MARKER_RE.match(txt)
        if m_cg:
            aid = m_cg.group(1)
            asset = cg_by_id.get(aid)
            if asset is not None and aid != last_cg_id:
                # Never emit scene_sep immediately adjacent to an image
                pending_sep = False
                prose_since_sep = 0
                last_cg_id = aid
                out.append({
                    "kind": "image",
                    "asset_id": asset["asset_id"],
                    "group_id": asset["group_id"],
                    "src": asset["rel_path"],
                    "caption": "",
                })
            continue

        cleaned = _clean_prose_text(txt)
        if not cleaned:
            continue

        if pending_sep:
            if out and out[-1].get("kind") != "image" and not (
                out[-1].get("kind") == "section" and out[-1].get("role") == "scene_sep"
            ):
                out.append({
                    "kind": "section",
                    "role": "scene_sep",
                    "speaker": "",
                    "text": "— ✦ —",
                })
            pending_sep = False
            prose_since_sep = 0

        speaker = _clean_prose_text(r.get("speaker") or "")
        if not speaker and cleaned.startswith(("「", "『")):
            rec_kind = "speech"
        elif speaker:
            rec_kind = "speech"
        else:
            rec_kind = "narration"

        out.append({
            "kind": rec_kind,
            "speaker": speaker,
            "text": cleaned,
        })
        last_cg_id = None
        prose_since_sep += 1

    # Ensure no trailing scene_sep
    while out and out[-1].get("kind") == "section" and out[-1].get("role") == "scene_sep":
        out.pop()
    while out and out[0].get("kind") == "section" and out[0].get("role") == "scene_sep":
        out.pop(0)
    return out


def _extract_scene_name(lines: list[str]) -> str:
    for l in lines:
        ls = l.strip()
        if "mov $100" in ls.lower():
            m = re.search(r'"([^"]+)"', ls)
            if m:
                raw = m.group(1).strip()
                m_ep = re.match(r"^ＥＰ[１２３４1-4]『(.+?)』$", raw)
                if m_ep:
                    return m_ep.group(1).strip()
                return raw
    return ""


def _snippet_title(records: list[dict[str, Any]]) -> str:
    for r in records:
        if r.get("kind") not in ("speech", "narration"):
            continue
        t = re.sub(r"^[—…\s「『]+", "", r.get("text", "")).strip()
        t = t.rstrip("」』")
        if len(t) >= 4:
            return (t[:16] + "…") if len(t) > 16 else t
    return "场景"


def _slice_story_blocks(text: str) -> dict[str, list[str]]:
    """Slice nscript.dat from *KQA0101 onward into canonical node_id -> raw lines."""
    all_lines = text.splitlines()
    idx_start = next(i for i, l in enumerate(all_lines) if l.strip() == "*KQA0101")
    blocks: dict[str, list[str]] = {}
    cur_id: str | None = None

    for raw in all_lines[idx_start:]:
        ls = raw.strip()
        m_lab = _LABEL_LINE_RE.match(ls)
        if m_lab:
            lab = m_lab.group(1)
            # Keep *memo* inline inside its containing scene
            if _MEMO_LABEL_RE.match(lab):
                continue
            if lab == "KQC2":
                cur_id = "KQC2_HEAD"
            else:
                cur_id = lab
            blocks.setdefault(cur_id, [])
            continue
        if cur_id is not None and cur_id.startswith("KQC2"):
            m_karin = _KARIN_MARK_RE.match(ls)
            if m_karin:
                cur_id = f"KQC2_{m_karin.group(1)}{m_karin.group(2)}"
                blocks.setdefault(cur_id, [])
                continue
        if cur_id is not None:
            blocks[cur_id].append(raw)

    blocks.pop("KQC2_HEAD", None)
    return blocks


def build_killerqueen_graph(
    script_path: Path = DEFAULT_SCRIPT_PATH,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
) -> dict[str, Any]:
    assets, cg_by_id = _load_manifest_assets(manifest_path)
    text = NS.decode_nsc(script_path.read_bytes())
    raw_blocks = _slice_story_blocks(text)

    ordered_ids = list(raw_blocks.keys())
    ep_a = [nid for nid in ordered_ids if nid.startswith("KQA")]
    ep_b = [nid for nid in ordered_ids if nid.startswith("KQB")]
    ep_c_pre = [nid for nid in ordered_ids if nid.startswith("KQC0") and int(nid[3:]) <= 203]
    ep_c_post = ["KQC1"] + [nid for nid in ordered_ids if nid.startswith("KQC0") and int(nid[3:]) >= 204]
    ep_k = [nid for nid in ordered_ids if nid.startswith("KQC2_")]
    ep_d = [nid for nid in ordered_ids if nid.startswith("KQD")]
    ep_ex = [nid for nid in ("OMAKE", "NGVOICE") if nid in raw_blocks]

    nodes: dict[str, dict[str, Any]] = {}
    nodes["ep_select"] = {
        "node_id": "ep_select",
        "title": "篇章选择（Episode Select）",
        "node_type": "hub",
        "records": [],
    }

    for nid in ep_a + ep_b + ep_c_pre + ep_c_post + ep_k + ep_d + ep_ex:
        lines = raw_blocks[nid]
        recs = _build_node_records(lines, cg_by_id)
        if nid in EPILOGUE_TITLES:
            ntype, title = EPILOGUE_TITLES[nid]
        elif nid == "OMAKE":
            ntype, title = "scene", "附录·全员座谈会"
        elif nid == "KQC1":
            ntype, title = "scene", "第2日·一个人去确认"
        else:
            ntype = "scene"
            m_kq = _KQ_SCENE_RE.match(nid)
            if m_kq:
                day = int(m_kq.group(2))
            elif nid.startswith("KQC2_"):
                day = int(nid[5:7])
            else:
                day = 1
            sname = _extract_scene_name(lines) or _snippet_title(recs)
            title = f"第{day}日·{sname}"

        nodes[nid] = {
            "node_id": nid,
            "title": title,
            "node_type": ntype,
            "records": recs,
        }

    edges: list[dict[str, Any]] = []

    def add_edge(
        src: str,
        dst: str,
        order_idx: int,
        edge_type: str = "jump",
        choice_text: str = "",
        condition: str = "",
        effects: dict[str, str] | None = None,
    ) -> None:
        edges.append({
            "src_node": src,
            "dst_node": dst,
            "order_idx": order_idx,
            "edge_type": edge_type,
            "choice_text": choice_text,
            "condition": condition,
            "effects": effects or {},
            "is_dead_end": 0,
        })

    # Episode Select hub edges
    add_edge("ep_select", ep_a[0], 0, edge_type="choice", choice_text="Episode 1：咲实编")
    add_edge("ep_select", ep_b[0], 1, edge_type="cond", condition="若篇章解锁进度 ≥ 1")
    add_edge("ep_select", ep_c_pre[0], 2, edge_type="cond", condition="若篇章解锁进度 ≥ 2")
    add_edge(
        "ep_select",
        ep_d[0],
        3,
        edge_type="cond",
        condition="若渚编通关 = 1 且 卡琳编通关 = 1",
    )
    if ep_ex:
        add_edge("ep_select", ep_ex[0], 4, edge_type="cond", condition="若总结编通关 = 1")

    def chain(seq: list[str]) -> None:
        for i in range(len(seq) - 1):
            add_edge(seq[i], seq[i + 1], 0, edge_type="jump")

    chain(ep_a)
    chain(ep_b)
    chain(ep_c_pre)
    # Real interactive csel at KQC0203
    add_edge(
        ep_c_pre[-1],
        ep_c_post[0],
        0,
        edge_type="choice",
        choice_text="「一个人去确认」",
    )
    add_edge(
        ep_c_pre[-1],
        ep_k[0],
        1,
        edge_type="choice",
        choice_text="「大家一起去确认」",
    )
    chain(ep_c_post)
    chain(ep_k)
    chain(ep_d)
    if len(ep_ex) > 1:
        chain(ep_ex)

    config: dict[str, Any] = {
        "long_fork_chars": 100000,
        "parts": [
            {"id": "route_ep1", "title": "第一部　咲实编（Episode 1）", "entry": ep_a[0]},
            {"id": "route_ep2", "title": "第二部　丽佳编（Episode 2）", "entry": ep_b[0]},
            {"id": "route_ep3_nagisa", "title": "第三部　渚编（Episode 3-1）", "entry": ep_c_pre[0]},
            {"id": "route_ep3_karin", "title": "第四部　卡琳编（Episode 3-2）", "entry": ep_k[0]},
            {"id": "route_ep4", "title": "第五部　总结编（Episode 4）", "entry": ep_d[0]},
        ],
        "walkthrough_routes": [
            {
                "id": "route_ep1",
                "part_title": "第一部　咲实编（Episode 1）",
                "divider_title": "■ 咲实编",
                "entry": ep_a[0],
                "target_ends": [ep_a[-1]],
                "clear_effects": {"篇章解锁进度": "=1"},
            },
            {
                "id": "route_ep2",
                "part_title": "第二部　丽佳编（Episode 2）",
                "divider_title": "■ 丽佳编",
                "entry": ep_b[0],
                "target_ends": [ep_b[-1]],
                "clear_effects": {"篇章解锁进度": "=2"},
            },
            {
                "id": "route_ep3_nagisa",
                "part_title": "第三部　渚编（Episode 3-1）",
                "divider_title": "■ 渚编",
                "entry": ep_c_pre[0],
                "target_ends": [ep_c_post[-1]],
                "clear_effects": {"渚编通关": "+1"},
            },
            {
                "id": "route_ep3_karin",
                "part_title": "第四部　卡琳编（Episode 3-2）",
                "divider_title": "■ 卡琳编",
                "entry": ep_k[0],
                "target_ends": [ep_k[-1]],
                "clear_effects": {"卡琳编通关": "+1"},
            },
            {
                "id": "route_ep4",
                "part_title": "第五部　总结编（Episode 4 · True End）",
                "divider_title": "■ 总结编（True End）",
                "entry": ep_d[0],
                "target_ends": [ep_d[-1]],
                "clear_effects": {"总结编通关": "+1"},
            },
        ],
    }
    if ep_ex:
        config["parts"].append({
            "id": "route_extra",
            "title": "附录　座谈会与 NG 语音",
            "entry": ep_ex[0],
            "standalone": True,
        })
        config["walkthrough_routes"].append({
            "id": "route_extra",
            "part_title": "附录　座谈会与 NG 语音",
            "divider_title": "■ 附录·座谈会与 NG 语音",
            "entry": ep_ex[0],
            "target_ends": [ep_ex[-1]],
            "standalone": True,
            "clear_effects": {},
        })

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "nscripter",
        "entry_node": "ep_select",
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def import_to_db(
    script_path: Path = DEFAULT_SCRIPT_PATH,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    db_path: Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    payload = build_killerqueen_graph(script_path, manifest_path)
    db = StoryGraphDB(db_path)
    db.replace_book(
        book_id=payload["book_id"],
        title=payload["title"],
        engine=payload["engine"],
        entry_node=payload["entry_node"],
        config=payload["config"],
        nodes=payload["nodes"],
        edges=payload["edges"],
        assets=payload["assets"],
    )
    return db.get_stats(payload["book_id"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import 054-Killer Queen into StoryGraphDB")
    parser.add_argument("--script", type=Path, default=DEFAULT_SCRIPT_PATH)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args(argv)
    stats = import_to_db(args.script, args.manifest, args.db)
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
