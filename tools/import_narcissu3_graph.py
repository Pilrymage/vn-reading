#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Import 098-Narcissu (Narcissu 3rd) into StoryGraphDB (Tier 2, kinetic).

Parses all 82 `.mjo` story scripts directly from `update.arc` (GBK + CP932 mixed
patch), organizes the 8 anthology works into `parts` + `walkthrough_routes`:
  1. 第一部　narcissu（2005・第1作）            nar1_00 .. nar1_08 (end_true)
  2. 第二部　narcissu SIDE 2nd（2007・第2作）   nar2_01 .. nar2_20 (end_good, standalone)
  3. 外伝　narcissu 姬子终章                    hime_ep (end_good, standalone)
  4. 第三部①　死神の花嫁（ごぉ）                 nara00 .. nara10 (end_good, standalone)
  5. 第三部②　メサイア（早狩武志）               narb00 .. narb13 (end_good, standalone)
  6. 第三部③　小さなイリス（片岡とも）           nar3_00 .. nar3_08 (end_good, standalone)
  7. 第三部④　-Ci- シーラスの高さへ（酸橙ひびき） nard00 .. nard16 (end_true, standalone)
  8. 附录　product（片冈とも あとがき & 汉化后记） product (end_good, standalone)

Fixes CP932-encoded speaker tags (`カズアキ`->`和昭`, `チサト`->`千里`,
`主人公`->`主角`, `イリス`->`伊丽丝`, `0x81 0x40`->empty, `0x90 0xba`->`声`, etc.),
strips raw untitled pagebreaks, emits `— ✦ —` scene separators at BG/fade
transitions, and mounts inline Event CGs from `data/cg_assets/098-Narcissu/manifest.json`.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import engine_misc_majiro as mj  # noqa: E402
import extract_misc as EM  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "098-Narcissu"
BOOK_TITLE = "Narcissu 3rd"
DEFAULT_GAME_DIR = Path(r"F:\Galgame\_extract\098-Narcissu\Narcissu 3rd")
DEFAULT_MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"
BG_LOAD_HASH = 0xA4EB1E4C

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")
_PUNCT_END_RE = re.compile(r"[。，、！？…—：；,.!?;:\-\"”’」』）\)]$")
_SPEAKER_TAG_RE = re.compile(r"^【([^】]{0,16})】(.*)$", re.S)

# CP932 speaker tags left untranslated by the GBK patch (verified across all 82 scripts)
_CP932_SPEAKER_MAP: dict[str, str] = {
    "\u3000": "",
    "カズアキ": "和昭",
    "チサト": "千里",
    "主人公": "主角",
    "英治": "英治",
    "イリス": "伊丽丝",
    "志道": "志道",
    "★妹": "妹妹",
    "佐野": "佐野",
    "衛兵": "卫兵",
    "蒔絵": "莳绘",
    "老婆": "老婆婆",
    "海璃": "海璃",
    "子供イリス": "小伊丽丝",
    "医師": "医生",
    "＠姫子": "姬子",
    "敵": "敌人",
    "男": "男",
    "声": "声",
    "司祭": "司祭",
    "誰か": "某人",
    "依頼主": "委托人",
    "おっさん兵Ｂ": "大叔兵Ｂ",
    "おっさんＤ": "大叔Ｄ",
    "おっさんＣ": "大叔Ｃ",
    "おっさんＢ": "大叔Ｂ",
    "看護師": "护士",
    "麻酔師": "麻醉师",
    "看護士＠蒔絵": "护士·莳绘",
    "男性貴族": "男性贵族",
    "男性使者": "男性使者",
}

PARTS_PLAN: list[dict[str, Any]] = [
    {
        "id": "part_nar1",
        "title": "第一部　narcissu（2005・第1作）",
        "divider": "■ 第一部　narcissu",
        "stems": [f"nar1_{i:02d}" for i in range(9)],
        "chap_label": "narcissu",
        "end_title": "终章　narcissu",
        "end_type": "end_true",
        "standalone": False,
    },
    {
        "id": "part_nar2",
        "title": "第二部　narcissu SIDE 2nd（2007・第2作）",
        "divider": "■ 第二部　narcissu SIDE 2nd",
        "stems": [f"nar2_{i:02d}" for i in range(1, 21)],
        "chap_label": "SIDE 2nd",
        "end_title": "终章　narcissu SIDE 2nd",
        "end_type": "end_good",
        "standalone": True,
    },
    {
        "id": "part_hime",
        "title": "外伝　narcissu 姬子终章（Himeko's Epilogue）",
        "divider": "■ 外伝　姬子终章",
        "stems": ["hime_ep"],
        "chap_label": "姬子终章",
        "end_title": "终章　姬子终章",
        "end_type": "end_good",
        "standalone": True,
    },
    {
        "id": "part_nara",
        "title": "第三部①　死神の花嫁（ごぉ）",
        "divider": "■ 第三部①　死神の花嫁",
        "stems": [f"nara{i:02d}" for i in range(11)],
        "chap_label": "死神の花嫁",
        "end_title": "终章　死神の花嫁",
        "end_type": "end_good",
        "standalone": True,
    },
    {
        "id": "part_narb",
        "title": "第三部②　メサイア（早狩武志）",
        "divider": "■ 第三部②　メサイア",
        "stems": [f"narb{i:02d}" for i in range(14)],
        "chap_label": "メサイア",
        "end_title": "终章　メサイア",
        "end_type": "end_good",
        "standalone": True,
    },
    {
        "id": "part_nar3",
        "title": "第三部③　小さなイリス（片岡とも）",
        "divider": "■ 第三部③　小さなイリス",
        "stems": [f"nar3_{i:02d}" for i in range(9)],
        "chap_label": "小さなイリス",
        "end_title": "终章　小さなイリス",
        "end_type": "end_good",
        "standalone": True,
    },
    {
        "id": "part_nard",
        "title": "第三部④　-Ci- シーラスの高さへ（酸橙ひびき）",
        "divider": "■ 第三部④　-Ci- シーラスの高さへ",
        "stems": [f"nard{i:02d}" for i in range(17)],
        "chap_label": "-Ci-",
        "end_title": "终章　-Ci- シーラスの高さへ",
        "end_type": "end_true",
        "standalone": True,
    },
    {
        "id": "part_product",
        "title": "附录　product（片冈とも あとがき & 汉化后记）",
        "divider": "■ 附录　あとがき",
        "stems": ["product"],
        "chap_label": "附录",
        "end_title": "终章　あとがき・汉化后记",
        "end_type": "end_good",
        "standalone": True,
    },
]


def _decode_body(raw: bytes) -> str:
    # Replace CP932 full-width space 0x81 0x40 (which decodes as '丂' in GBK) before GBK decode
    cleaned = raw.replace(b"\x81\x40", b"\xa1\xa1")
    txt = EM._punctuate(EM._decode_cn(cleaned))
    txt = EM._clean_cn(txt)
    txt = _CTRL_RE.sub("", txt).strip()
    return txt


def _decode_speaker(raw: bytes) -> str | None:
    """Decode raw speaker chunk; returns None if it looks like narration rather than a speaker."""
    try:
        cp = raw.decode("cp932").strip()
    except UnicodeDecodeError:
        cp = ""
    if cp in _CP932_SPEAKER_MAP:
        return _CP932_SPEAKER_MAP[cp]
    if cp and any("\u3040" <= c <= "\u30ff" for c in cp):
        return cp.lstrip("＠★").strip()

    txt = _decode_body(raw).strip()
    if not txt:
        return ""
    if txt in ("＠", "　"):
        return ""
    txt = txt.lstrip("＠★").strip()
    if len(txt) > 14 or _PUNCT_END_RE.search(txt) or any(q in txt for q in ("「", "『", "」", "』")):
        return None
    return txt


def _usable_line(text: str) -> bool:
    if not text:
        return False
    return EM.usable(text)


def parse_script(mjo_bytes: bytes, cg_by_id: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    sc = mj.Mjo(mjo_bytes)
    sc.decrypt()
    insns = mj.disassemble(sc.bytecode())

    events: list[tuple[Any, ...]] = []
    buf: list[bytes] = []

    def flush_buf() -> None:
        nonlocal buf
        if not buf:
            return
        if len(buf) >= 2:
            rest = "".join(_decode_body(x) for x in buf[1:]).strip()
            if rest.startswith(("「", "『")):
                sp = _decode_speaker(buf[0])
                if sp is not None:
                    if _usable_line(rest):
                        events.append(("text", sp, rest))
                    buf = []
                    return
        joined = "".join(_decode_body(x) for x in buf).strip()
        buf = []
        if not _usable_line(joined):
            return
        m_tag = _SPEAKER_TAG_RE.match(joined)
        if m_tag:
            sp = m_tag.group(1).strip()
            body = m_tag.group(2).strip()
            if _usable_line(body):
                events.append(("text", sp, body))
            return
        events.append(("text", "", joined))

    for k, ins in enumerate(insns):
        if ins.op == 0x840 and ins.raw:
            buf.append(ins.raw)
        elif ins.op == 0x842 and ins.raw in (b"p", b"w"):
            flush_buf()
        elif ins.op in (0x80F, 0x810) and ins.hash_ == BG_LOAD_HASH:
            flush_buf()
            stem = ""
            for j in range(k - 1, max(-1, k - 5), -1):
                if insns[j].op == 0x801 and insns[j].string:
                    stem = insns[j].string.strip().lower()
                    break
            if stem:
                events.append(("cg" if stem in cg_by_id else "bg", stem))
    flush_buf()

    out: list[dict[str, Any]] = []
    seen_cgs: set[str] = set()
    pending_cg: str | None = None
    pending_sep = False
    prose_since = 0

    def flush_pending_cg() -> None:
        nonlocal pending_cg, pending_sep, prose_since
        if pending_cg is None:
            return
        asset = cg_by_id.get(pending_cg)
        if asset is not None and pending_cg not in seen_cgs:
            seen_cgs.add(pending_cg)
            pending_sep = False
            prose_since = 0
            if out and out[-1].get("kind") == "section" and out[-1].get("role") == "scene_sep":
                out.pop()
            out.append({
                "kind": "image",
                "asset_id": asset["asset_id"],
                "group_id": asset["group_id"],
                "src": asset["rel_path"],
                "caption": asset.get("caption") or "",
            })
        pending_cg = None

    for ev in events:
        if ev[0] == "bg":
            if prose_since >= 10:
                pending_sep = True
        elif ev[0] == "cg":
            st = ev[1]
            if st in seen_cgs:
                if prose_since >= 10:
                    pending_sep = True
            else:
                pending_cg = st
        else:
            _, sp, body = ev
            body = _CTRL_RE.sub("", body).strip()
            if not body:
                continue
            flush_pending_cg()
            if pending_sep and out and out[-1].get("kind") != "image" and out[-1].get("role") != "scene_sep":
                out.append({
                    "kind": "section",
                    "role": "scene_sep",
                    "speaker": "",
                    "text": "— ✦ —",
                })
                prose_since = 0
            pending_sep = False
            is_q = (body.startswith(("「", "『")) and body.endswith(("」", "』")))
            out.append({
                "kind": "speech" if (sp or is_q) else "narration",
                "speaker": sp,
                "text": body,
            })
            prose_since += 1

    flush_pending_cg()
    while out and out[-1].get("kind") == "section" and out[-1].get("role") == "scene_sep":
        out.pop()
    return out


def build_payload(
    game_dir: Path = DEFAULT_GAME_DIR,
    manifest_path: Path = DEFAULT_MANIFEST,
) -> dict[str, Any]:
    doc = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets = list(doc.get("assets") or [])
    cg_by_id = {
        str(a["asset_id"]).lower(): a
        for a in assets
        if not a.get("is_cover")
    }

    ublob = (game_dir / "update.arc").read_bytes()
    by_name = {e.name.lower(): e for e in mj.read_arc(ublob)}

    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []
    parts: list[dict[str, Any]] = []
    routes: list[dict[str, Any]] = []

    for part_def in PARTS_PLAN:
        stems = part_def["stems"]
        ids: list[str] = []
        for idx, stem in enumerate(stems):
            ent = by_name.get(f"{stem}.mjo")
            if ent is None:
                raise FileNotFoundError(f"Missing {stem}.mjo in update.arc")
            recs = parse_script(ublob[ent.offset : ent.offset + ent.size], cg_by_id)
            is_last = idx == len(stems) - 1
            title = part_def["end_title"] if is_last else f"第 {idx + 1} 幕　{part_def['chap_label']}（{stem}）"
            ntype = part_def["end_type"] if is_last else "scene"
            nodes[stem] = {
                "node_id": stem,
                "title": title,
                "node_type": ntype,
                "records": recs,
            }
            ids.append(stem)

        for a, b in zip(ids, ids[1:]):
            edges.append({
                "src_node": a,
                "dst_node": b,
                "order_idx": 0,
                "edge_type": "jump",
                "choice_text": "",
                "condition": "",
                "effects": {},
                "is_dead_end": 0,
            })

        part_obj: dict[str, Any] = {
            "id": part_def["id"],
            "title": part_def["title"],
            "entry": ids[0],
        }
        route_obj: dict[str, Any] = {
            "id": part_def["id"],
            "part_title": part_def["title"],
            "divider_title": part_def["divider"],
            "entry": ids[0],
            "target_ends": [ids[-1]],
            "clear_effects": {},
        }
        if part_def["standalone"]:
            part_obj["standalone"] = True
            route_obj["standalone"] = True
        parts.append(part_obj)
        routes.append(route_obj)

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "majiro",
        "entry_node": PARTS_PLAN[0]["stems"][0],
        "config": {
            "is_kinetic": True,
            "long_fork_chars": 100000,
            "parts": parts,
            "walkthrough_routes": routes,
            "import_meta": {
                "parsed_scripts": len(nodes),
                "total_story_scripts": 82,
                "unresolved_jumps": 0,
                "label_mismatches": 0,
            },
        },
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Import 098-Narcissu into StoryGraphDB")
    ap.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = ap.parse_args()

    payload = build_payload()
    db = StoryGraphDB(args.db)
    for attempt in range(8):
        try:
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
            break
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc).lower() or attempt == 7:
                raise
            time.sleep(2 * (attempt + 1))

    stats = db.get_stats(BOOK_ID)
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
