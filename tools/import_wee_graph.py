#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Import WORLD END ECONOMiCA episodes 01-03 into StoryGraphDB (Tier 2 Walkthrough-ready).

Parses the KiriKiri `.ks` scenario scripts from the game archives under
`F:\Galgame\_extract\4500*`, extracting:
  - Clean Traditional Chinese dialogue with real `【Speaker】` attribution
  - Genuine `— ✦ —` scene separators from `macro.ks` transition macros and
    `main/envinit.tjs` stage/background changes
  - Inline Event CGs (`kind="image"`) matched against each book's `manifest.json`
  - Authentic linear kinetic novel CFG (`config["is_kinetic"] = True`,
    `end_true` terminal, L1 chapter headings, and `walkthrough_routes`)

Usage:
    python tools/import_wee_graph.py
    python tools/import_wee_graph.py --books 45001-WEE1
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

import engine_kirikiri_ks as KK  # noqa: E402
import krkrxp3  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

CN_NUM = "零一二三四五六七八九"

EPISODES: dict[str, dict[str, Any]] = {
    "45001-WEE1": {
        "title": "WORLD END ECONOMiCA episode.01",
        "extract_dir": Path(r"F:\Galgame\_extract\45001-WEE1\WORLD END ECONOMiCA EP 1"),
        "act": 1,
        "chap_base": 1,
        "expected_batches": 8,
    },
    "45002-WORLD END ECONOMiCA EP.02": {
        "title": "WORLD END ECONOMiCA episode.02",
        "extract_dir": Path(
            r"F:\Galgame\_extract\45002-WORLD END ECONOMiCA EP.02\WORLD END ECONOMiCA EP.02"
        ),
        "act": 2,
        "chap_base": 9,
        "expected_batches": 11,
    },
    "45003-WORLD END ECONOMiCA EP.03": {
        "title": "WORLD END ECONOMiCA episode.03",
        "extract_dir": Path(
            r"F:\Galgame\_extract\45003-WORLD END ECONOMiCA EP.03\WORLD END ECONOMiCA ep3"
        ),
        "act": 3,
        "chap_base": 20,
        "expected_batches": 11,
    },
}

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")
_INLINE_TAG_RE = re.compile(r"\[[^\]]{0,240}\]")
_ANY_TAG_RE = re.compile(r"\[([^\]]+)\]")
_SPEAKER_LINE_RE = re.compile(r"^【([^】]{1,24})】(.*)$", re.S)
_JUMP_STORAGE_RE = re.compile(
    r"\[jump\s+[^\]]*storage\s*=\s*[\"']?([^\"'\s\]]+)", re.I
)

SEP_MACROS = {"場面転換", "時間経過", "回想開始", "回想終了", "場所移動"}


def _cn(n: int) -> str:
    if n < 10:
        return CN_NUM[n]
    if n < 20:
        return "十" + (CN_NUM[n % 10] if n % 10 else "")
    tens, ones = divmod(n, 10)
    return CN_NUM[tens] + "十" + (CN_NUM[ones] if ones else "")


def _load_stages_map(extract_dir: Path) -> dict[str, str]:
    """Extract `stage_name -> normalized_bg_id` from `main/envinit.tjs` inside data.xp3."""
    xp3_path = extract_dir / "data.xp3"
    if not xp3_path.is_file():
        return {}
    arc = krkrxp3.XP3(xp3_path, silent=True)
    env_txt = ""
    for f in arc:
        if "envinit" in f.file_path.lower():
            env_txt = KK.decode(f.read())
            break
    if not env_txt:
        return {}

    start = env_txt.find('"stages"')
    if start < 0:
        return {}
    end = env_txt.find('"defaultTime"', start)
    block = env_txt[start:end] if end > start else env_txt[start:]

    stages: dict[str, str] = {}
    for m in re.finditer(
        r'"([^"]+)"\s*=>\s*%\[[^\]]*?"image"\s*=>\s*"([^"]+)"', block, re.S
    ):
        stage_name = m.group(1).strip()
        img_raw = m.group(2).strip()
        img_norm = re.sub(r"(_TIME.*|_full)$", "", img_raw).lower()
        stages[stage_name] = img_norm
    return stages


def _pick_chinese_scenarios(extract_dir: Path) -> dict[str, str]:
    """Collect scenario `.ks` scripts, preferring 8xx Chinese patch over 0xx/4xx."""
    scripts = KK.collect_from_dir(extract_dir) or KK.collect_scripts(extract_dir)
    story = {
        n: v[0]
        for n, v in scripts.items()
        if "scenario" in n.lower() and "macro" not in n.lower()
    }
    by_scene: dict[tuple[str, int], list[tuple[int, str, str]]] = {}
    plain: dict[str, str] = {}
    for n, txt in story.items():
        key = KK.scene_key(n)
        if key is None:
            plain[n] = txt
            continue
        batch, idx = key
        by_scene.setdefault((batch, idx % 100), []).append((idx // 100, n, txt))

    chosen: dict[str, str] = {}
    for versions in by_scene.values():
        # Prefer 8xx (Chinese), then 0xx, then others
        versions.sort(key=lambda x: 0 if x[0] == 8 else (1 if x[0] == 0 else 2))
        _lang, name, txt = versions[0]
        chosen[name] = txt
    chosen.update(plain)
    return chosen


def _verify_linear_chain(chosen: dict[str, str]) -> list[tuple[str, str]]:
    """Trace the jump chain from the first `sc01` script to `end.ks`."""
    by_base = {Path(n).name: (n, t) for n, t in chosen.items()}
    sc_bases = sorted(b for b in by_base if b.startswith("sc"))
    if not sc_bases:
        raise RuntimeError("No scNN-MMM.ks files found")

    ordered: list[tuple[str, str]] = []
    seen: set[str] = set()
    cur: str | None = sc_bases[0]
    unresolved = 0
    while cur and cur not in seen:
        if cur not in by_base:
            unresolved += 1
            break
        seen.add(cur)
        full_name, text = by_base[cur]
        ordered.append((full_name, text))
        targets: list[str] = []
        for ln in text.splitlines():
            s = ln.strip()
            if not s or s.startswith(";"):
                continue
            for m in _JUMP_STORAGE_RE.finditer(s):
                targets.append(m.group(1))
        nxt = targets[0] if targets else None
        if nxt == "end.ks":
            cur = None
            break
        cur = nxt

    if unresolved > 0 or len(ordered) != len(sc_bases):
        raise RuntimeError(
            f"Jump chain mismatch: walked {len(ordered)} of {len(sc_bases)} scenes (unresolved={unresolved})"
        )
    return ordered


def _match_cg_token(inner: str, cg_map: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    """Return matching manifest asset dict if a KiriKiri tag references an Event CG."""
    for tok in re.split(r"[\s=,\"']+", inner.lower()):
        if not tok:
            continue
        if tok in cg_map:
            return cg_map[tok]
    return None


def _clean_prose(raw: str) -> str:
    body = _INLINE_TAG_RE.sub("", raw).replace("`[", "[")
    body = _CTRL_RE.sub("", body)
    return body.strip()


def _sanitize_records(raw_recs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Enforce Tier 2 scene_sep invariants (no leading/trailing, no adjacent image/sep)."""
    cleaned: list[dict[str, Any]] = []
    for rec in raw_recs:
        is_sep = rec.get("kind") == "section" and rec.get("role") == "scene_sep"
        if is_sep:
            if not cleaned:
                continue
            prev = cleaned[-1]
            # Never emit scene_sep right after a heading section, image, or another scene_sep
            if prev.get("kind") in ("image", "section"):
                continue
        elif rec.get("kind") == "image":
            if (
                cleaned
                and cleaned[-1].get("kind") == "section"
                and cleaned[-1].get("role") == "scene_sep"
            ):
                cleaned.pop()
        cleaned.append(rec)

    while (
        cleaned
        and cleaned[-1].get("kind") == "section"
        and cleaned[-1].get("role") == "scene_sep"
    ):
        cleaned.pop()
    return cleaned


def _parse_scene_records(
    text: str,
    scene_heading: str,
    stages_map: dict[str, str],
    cg_map: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Parse one `.ks` scene script into StoryGraph records."""
    raw_recs: list[dict[str, Any]] = [
        {"kind": "section", "speaker": "", "text": scene_heading}
    ]
    pending_sep = False
    cur_stage: str | None = None
    prev_cg: str | None = None
    lines_since_sep = 0

    lines = text.splitlines()
    i = 0
    while i < len(lines):
        raw_line = lines[i].rstrip("\r")
        s = raw_line.strip()
        i += 1

        if not s or s.startswith((";", "*", "@", "#")):
            continue
        if s.lower().startswith(("function", "endfunction")):
            continue

        # Process KiriKiri command tags on this line (both standalone & inline)
        for tm in _ANY_TAG_RE.finditer(s):
            inner = tm.group(1).strip()
            if not inner:
                continue
            parts = re.split(r"[\s=]+", inner)
            cmd = parts[0] if parts else ""
            cmd_low = cmd.lower()
            is_hide = "hide" in [p.lower() for p in parts] or cmd_low == "hideall"

            if cmd in SEP_MACROS:
                if lines_since_sep >= 2:
                    pending_sep = True
            elif cmd in stages_map:
                norm_bg = stages_map[cmd]
                if cur_stage is not None and norm_bg != cur_stage and lines_since_sep >= 3:
                    pending_sep = True
                cur_stage = norm_bg

            asset = _match_cg_token(inner, cg_map)
            if asset is not None:
                aid = str(asset["asset_id"])
                if is_hide:
                    if prev_cg == aid:
                        prev_cg = None
                else:
                    if aid != prev_cg:
                        raw_recs.append({
                            "kind": "image",
                            "asset_id": aid,
                            "caption": str(asset.get("caption") or aid),
                            "speaker": "",
                            "text": "",
                        })
                        prev_cg = aid
                        pending_sep = False
                        lines_since_sep = 0
            elif is_hide and cmd_low == "ev":
                prev_cg = None

        if s.startswith("[") and s.endswith("]"):
            continue

        body = _clean_prose(raw_line)
        if not body:
            continue

        if pending_sep and lines_since_sep >= 1:
            raw_recs.append({
                "kind": "section",
                "role": "scene_sep",
                "speaker": "",
                "text": "— ✦ —",
            })
            lines_since_sep = 0
        pending_sep = False

        m_spk = _SPEAKER_LINE_RE.match(body)
        if m_spk:
            speaker = m_spk.group(1).strip()
            rest = m_spk.group(2).strip()
            # Merge immediate continuation line if an utterance quote spans two lines
            if rest.startswith("「") and not rest.endswith(("」", "」」", "』")):
                j = i
                while j < len(lines):
                    nxt_raw = lines[j].rstrip("\r")
                    nxt_s = nxt_raw.strip()
                    if not nxt_s or nxt_s.startswith((";", "*", "@", "#")):
                        j += 1
                        continue
                    if nxt_s.startswith("[") and nxt_s.endswith("]"):
                        j += 1
                        continue
                    nxt_body = _clean_prose(nxt_raw)
                    if (
                        nxt_body
                        and not _SPEAKER_LINE_RE.match(nxt_body)
                        and ("」" in nxt_body or "』" in nxt_body)
                        and not nxt_body.startswith(("「", "『"))
                    ):
                        rest = f"{rest}{nxt_body}"
                        i = j + 1
                    break
            if not rest:
                continue
            raw_recs.append({"kind": "speech", "speaker": speaker, "text": rest})
        else:
            raw_recs.append({"kind": "narration", "speaker": "", "text": body})
        lines_since_sep += 1

    return _sanitize_records(raw_recs)


def build_episode_graph(book_id: str, meta: dict[str, Any]) -> dict[str, Any]:
    extract_dir: Path = meta["extract_dir"]
    if not extract_dir.is_dir():
        raise FileNotFoundError(f"Extract dir not found: {extract_dir}")

    manifest_path = REPO_ROOT / "data" / "cg_assets" / book_id / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Manifest not found: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets = list(manifest.get("assets") or [])
    cg_map = {
        str(a["asset_id"]).lower(): a
        for a in assets
        if a.get("asset_id") and not a.get("is_cover")
    }

    stages_map = _load_stages_map(extract_dir)
    chosen = _pick_chinese_scenarios(extract_dir)
    ordered_scenes = _verify_linear_chain(chosen)

    # Group scenes by scNN batch
    batches: dict[int, list[tuple[str, str]]] = {}
    for fname, text in ordered_scenes:
        key = KK.scene_key(fname)
        if key is None:
            raise RuntimeError(f"Unexpected scenario filename without scNN-MMM: {fname}")
        batch_num = int(re.sub(r"\D", "", key[0]))
        batches.setdefault(batch_num, []).append((fname, text))

    sorted_batch_nums = sorted(batches)
    if len(sorted_batch_nums) != meta["expected_batches"]:
        raise RuntimeError(
            f"{book_id}: expected {meta['expected_batches']} chapters, got {len(sorted_batch_nums)}"
        )

    nodes: dict[str, dict[str, Any]] = {}
    node_order: list[str] = []
    parts_cfg: list[dict[str, Any]] = []

    chap_base = int(meta["chap_base"])
    act = int(meta["act"])

    # Pre-build chapter metadata
    batch_entries: list[tuple[int, int, str, list[str]]] = []
    for b_idx, b_num in enumerate(sorted_batch_nums):
        chap_num = chap_base + b_idx
        sc_list = batches[b_num]
        sc_nids: list[str] = []
        for s_idx, (fname, text) in enumerate(sc_list, 1):
            nid = f"sc{b_num:02d}_{s_idx:02d}"
            sc_nids.append(nid)
            is_last = (b_idx == len(sorted_batch_nums) - 1) and (s_idx == len(sc_list))
            if is_last:
                node_type = "end_true"
                if len(sc_list) == 1:
                    title = f"第 {chap_num} 章 · 终章"
                else:
                    title = f"第 {chap_num} 章 · 尾声（第 {s_idx} 场）"
            else:
                node_type = "scene"
                title = f"第 {chap_num} 章 · 第 {s_idx} 场"

            scene_heading = f"第 {s_idx} 场"
            recs = _parse_scene_records(text, scene_heading, stages_map, cg_map)
            nodes[nid] = {
                "node_id": nid,
                "title": title,
                "node_type": node_type,
                "records": recs,
            }
            node_order.append(nid)
        batch_entries.append((b_num, chap_num, f"第{_cn(act)}幕　第{_cn(chap_num)}章", sc_nids))

    for idx, (_b_num, _chap_num, p_title, sc_nids) in enumerate(batch_entries):
        stop_nodes = [batch_entries[idx + 1][3][0]] if idx + 1 < len(batch_entries) else []
        parts_cfg.append({
            "id": f"part_{idx + 1:03d}",
            "title": p_title,
            "entry": sc_nids[0],
            "stop_nodes": stop_nodes,
        })

    edges: list[dict[str, Any]] = []
    for idx in range(len(node_order) - 1):
        edges.append({
            "src_node": node_order[idx],
            "dst_node": node_order[idx + 1],
            "order_idx": idx,
            "edge_type": "next",
            "choice_text": "",
            "condition": "",
            "effects": {},
            "is_dead_end": 0,
        })

    entry_node = node_order[0]
    last_node = node_order[-1]
    book_title = str(meta["title"])

    config: dict[str, Any] = {
        "is_kinetic": True,
        "long_fork_chars": 100000,
        "import_meta": {
            "source": str(extract_dir),
            "parsed_scripts": len(ordered_scenes),
            "total_story_scripts": len(ordered_scenes),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
        },
        "parts": parts_cfg,
        "walkthrough_routes": [
            {
                "id": "main",
                "part_title": f"第一部　{book_title}",
                "divider_title": f"■ {book_title}",
                "entry": entry_node,
                "target_ends": [last_node],
                "standalone": True,
            }
        ],
    }

    return {
        "book_id": book_id,
        "title": book_title,
        "engine": "kirikiri",
        "entry_node": entry_node,
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def _replace_with_retry(db: StoryGraphDB, book: dict[str, Any]) -> None:
    for attempt in range(6):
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
            return
        except Exception as exc:
            if attempt < 5 and ("locked" in str(exc).lower() or "busy" in str(exc).lower()):
                time.sleep(1.5 * (attempt + 1))
                continue
            raise


def main() -> int:
    parser = argparse.ArgumentParser(description="Import WORLD END ECONOMiCA 1-3 StoryGraphs")
    parser.add_argument("--books", nargs="*", default=list(EPISODES))
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args()

    db = StoryGraphDB(args.db)
    for book_id in args.books:
        if book_id not in EPISODES:
            raise SystemExit(f"Unknown book_id: {book_id}")
        book = build_episode_graph(book_id, EPISODES[book_id])
        _replace_with_retry(db, book)

        chars = sum(
            sum(
                len((r.get("text") or "").strip())
                for r in n["records"]
                if r.get("kind") in ("speech", "narration", "text")
            )
            for n in book["nodes"].values()
        )
        speeches = sum(
            sum(1 for r in n["records"] if r.get("kind") == "speech" and (r.get("speaker") or "").strip())
            for n in book["nodes"].values()
        )
        inline_cgs = sum(
            sum(1 for r in n["records"] if r.get("kind") == "image")
            for n in book["nodes"].values()
        )
        seps = sum(
            sum(1 for r in n["records"] if r.get("kind") == "section" and r.get("role") == "scene_sep")
            for n in book["nodes"].values()
        )
        print(
            f"Imported {book_id}: nodes={len(book['nodes'])}, edges={len(book['edges'])}, "
            f"assets={len(book['assets'])}, inline_cgs={inline_cgs}, scene_seps={seps}, "
            f"speeches_with_spk={speeches}, chars={chars:,}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
