#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Batch migrator from `data/nitro_records/<best_root>.json` into StoryGraphDB.

Converts any linear or multi-part VN JSON record file into `StoryGraphDB`
(`books`, `nodes`, `edges`, `assets`), normalizes legacy `section` records to
`role="branch_item"` with `【...】` styling, attaches cover + Event CG assets
from `data/cg_assets/<book_id>/`, compiles via `graph_compile.compile_book()`
(appending `《附录：CG 画廊》` and passing through `cover`), verifies strict
character-count & status conservation, and writes back the updated JSON via
`emit.write_book()`.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from PIL import Image

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
DATA_DIR = REPO_ROOT / "data"
RECORDS_DIR = DATA_DIR / "nitro_records"
CG_ASSETS_DIR = DATA_DIR / "cg_assets"

if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import emit  # noqa: E402
import graph_compile  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

VARIANT_SUFFIXES = ("-tree", "-story", "-named", "-fixed")
EXTRA_META_KEYS = ("chapters", "parts", "tree", "source_records", "source_chars", "route", "coverage")
SUBSTANTIVE_KINDS = {"speech", "narration", "choice", "text", "image"}


def canonical_book_id(root: str) -> str:
    """Strip edition suffixes (`-tree`, `-story`, etc.) to get the canonical `<book_id>`."""
    changed = True
    while changed:
        changed = False
        for suf in VARIANT_SUFFIXES:
            if root.endswith(suf):
                root = root[: -len(suf)]
                changed = True
                break
    return root


def _bracket_heading(text: str) -> str:
    t = text.strip()
    if t.startswith("【") and t.endswith("】"):
        return t
    return f"【{t}】"


def _cg_group_from_stem(stem: str) -> str:
    """Derive canonical CG group_id from an asset filename stem."""
    s = stem.lower()
    if s.startswith("cover"):
        return "cover"
    # Strip trailing variant tags: _01a -> _01, ea300a -> ea300, cg04_1 -> cg04
    m = re.match(r"^(.+?)[_-](\d+)[a-z]$", s)
    if m:
        return f"{m.group(1)}_{m.group(2)}"
    m = re.match(r"^(.+?\d+)[a-z]+$", s)
    if m:
        return m.group(1)
    m = re.match(r"^([a-z]+\d+)[_-]\d+$", s)
    if m:
        return m.group(1)
    m = re.match(r"^(.+?)[_-]\d+$", s)
    if m and len(m.group(1)) >= 3:
        return m.group(1)
    return s


def load_cg_assets(book_id: str, assets_root: Path = CG_ASSETS_DIR) -> list[dict[str, Any]]:
    """Load `assets` list for `book_id` from `manifest.json` or folder scan."""
    book_dir = assets_root / book_id
    if not book_dir.is_dir():
        return []
    manifest_path = book_dir / "manifest.json"
    if manifest_path.is_file():
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        raw_assets = list(data.get("assets") or [])
        valid_assets: list[dict[str, Any]] = []
        for a in raw_assets:
            rel = str(a.get("rel_path") or "").strip()
            if not rel:
                continue
            p = REPO_ROOT / rel
            if p.is_file() and p.stat().st_size > 0:
                valid_assets.append(a)
        if valid_assets:
            return valid_assets

    # Fallback: scan image files directly in data/cg_assets/<book_id>/
    imgs = sorted(
        p
        for p in book_dir.iterdir()
        if p.is_file() and p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")
    )
    if not imgs:
        return []

    assets: list[dict[str, Any]] = []
    group_counts: dict[str, int] = {}
    cover_seen = False
    for p in imgs:
        with Image.open(p) as im:
            w, h = im.size
        rel_path = p.relative_to(REPO_ROOT).as_posix()
        mime = "image/png" if p.suffix.lower() == ".png" else "image/jpeg"
        is_cover = 1 if (not cover_seen and p.stem.lower().startswith("cover")) else 0
        if is_cover:
            cover_seen = True
            assets.append({
                "asset_id": p.stem,
                "group_id": "cover",
                "variant_idx": 0,
                "rel_path": rel_path,
                "mime": mime,
                "width": w,
                "height": h,
                "caption": f"{book_id} 封面",
                "is_cover": 1,
            })
            continue
        gid = _cg_group_from_stem(p.stem)
        v_idx = group_counts.get(gid, 0)
        group_counts[gid] = v_idx + 1
        assets.append({
            "asset_id": p.stem,
            "group_id": gid,
            "variant_idx": v_idx,
            "rel_path": rel_path,
            "mime": mime,
            "width": w,
            "height": h,
            "caption": p.stem,
            "is_cover": 0,
        })
    return assets


def _strip_prior_compiled_artifacts(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Make re-running migration idempotent by stripping prior gallery/part-jump boilerplate."""
    out: list[dict[str, Any]] = []
    for rec in records:
        if rec.get("kind") == "part" and rec.get("text") == "附录：CG 画廊":
            break
        if (
            rec.get("kind") == "section"
            and rec.get("role") == "jump_only"
            and (rec.get("text") or "").startswith("→ 进入「")
        ):
            continue
        out.append(rec)
    return out


def _normalize_record(rec: dict[str, Any]) -> dict[str, Any]:
    """Copy record and normalize legacy `section` styling to `branch_item` `【...】`."""
    out = dict(rec)
    if out.get("kind") == "section":
        role = (out.get("role") or "").strip()
        if not role:
            out["role"] = "branch_item"
            out["text"] = _bracket_heading(out.get("text") or "")
    return out


def records_to_story_graph(
    book_id: str,
    title: str,
    engine: str,
    records: list[dict[str, Any]],
    status: list[dict[str, Any]],
    assets: list[dict[str, Any]],
    orig_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Convert flat `emit` records + status into a `StoryGraphDB` payload."""
    cleaned = _strip_prior_compiled_artifacts(records)

    parts_data: list[dict[str, Any]] = []
    cur_part: dict[str, Any] | None = None
    cur_node_recs: list[dict[str, Any]] = []
    cur_node_title = ""
    cur_has_body = False
    node_seq = 0

    def ensure_part(p_title: str) -> dict[str, Any]:
        nonlocal cur_part
        p_idx = len(parts_data) + 1
        cur_part = {
            "id": f"part_{p_idx:03d}",
            "title": p_title or title or f"第 {p_idx} 部",
            "node_ids": [],
        }
        parts_data.append(cur_part)
        return cur_part

    nodes: list[dict[str, Any]] = []

    def flush_node() -> None:
        nonlocal cur_node_recs, cur_node_title, cur_has_body, node_seq
        if not cur_node_recs:
            return
        if cur_part is None:
            ensure_part(title or book_id)
        assert cur_part is not None
        node_seq += 1
        nid = f"n_{node_seq:05d}"
        ntitle = cur_node_title or cur_part["title"] or nid
        nodes.append({
            "node_id": nid,
            "title": ntitle,
            "node_type": "scene",
            "records": cur_node_recs,
        })
        cur_part["node_ids"].append(nid)
        cur_node_recs = []
        cur_node_title = ""
        cur_has_body = False

    for raw_rec in cleaned:
        rec = _normalize_record(raw_rec)
        kind = rec.get("kind") or "text"

        if kind == "part":
            flush_node()
            ensure_part((rec.get("text") or "").strip())
            continue

        if kind == "pagebreak":
            if cur_has_body:
                flush_node()
            cur_node_recs.append(rec)
            if rec.get("chapter_title"):
                cur_node_title = str(rec["chapter_title"]).strip()
            continue

        if kind == "section":
            if cur_has_body:
                flush_node()
            sec_title = (rec.get("chapter_title") or rec.get("text") or "").strip()
            if sec_title and not cur_node_title:
                cur_node_title = sec_title
            elif sec_title:
                cur_node_title = sec_title
            cur_node_recs.append(rec)
            continue

        if kind in SUBSTANTIVE_KINDS:
            cur_has_body = True
        cur_node_recs.append(rec)

    flush_node()

    # Ensure every configured part has at least 1 node
    parts_data = [p for p in parts_data if p["node_ids"]]
    if not nodes:
        ensure_part(title or book_id)
        nodes.append({
            "node_id": "n_00001",
            "title": title or book_id,
            "node_type": "scene",
            "records": [],
        })
        parts_data[-1]["node_ids"].append("n_00001")

    # Attach status records to the final node so StoryGraphDB + compile_book round-trip them
    if status:
        last_recs = list(nodes[-1]["records"])
        for srec in status:
            sr = dict(srec)
            sr["kind"] = "status"
            last_recs.append(sr)
        nodes[-1]["records"] = last_recs

    # Build sequential edges across all nodes and part config
    ordered_nids = [n["node_id"] for n in nodes]
    edges: list[dict[str, Any]] = []
    for i in range(len(ordered_nids) - 1):
        edges.append({
            "src_node": ordered_nids[i],
            "dst_node": ordered_nids[i + 1],
            "order_idx": 0,
            "edge_type": "next",
            "choice_text": "",
            "condition": "",
            "effects": {},
            "is_dead_end": 0,
        })

    parts_cfg: list[dict[str, Any]] = []
    for i, p in enumerate(parts_data):
        entry = p["node_ids"][0]
        stop_nodes = [parts_data[i + 1]["node_ids"][0]] if i + 1 < len(parts_data) else []
        parts_cfg.append({
            "id": p["id"],
            "title": p["title"],
            "entry": entry,
            "stop_nodes": stop_nodes,
        })

    config: dict[str, Any] = {
        "long_fork_chars": 100000,
        "parts": parts_cfg,
    }
    if orig_meta:
        config["orig_meta"] = orig_meta

    return {
        "book_id": book_id,
        "title": title,
        "engine": engine,
        "entry_node": ordered_nids[0],
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
    }


def _text_char_count(records: list[dict[str, Any]]) -> int:
    return sum(
        len((r.get("text") or "").strip())
        for r in records
        if (r.get("kind") or "text") in emit.TEXT_KINDS
    )


def migrate_one(
    json_path: Path,
    *,
    db_path: Path = DEFAULT_DB_PATH,
    assets_root: Path = CG_ASSETS_DIR,
    use_llm: bool = False,
    check_dedup: bool = False,
    write_json: bool = True,
) -> dict[str, Any]:
    """Import `<best_root>.json` into `StoryGraphDB`, compile, verify, and write back."""
    data = json.loads(json_path.read_text(encoding="utf-8"))
    best_root = data.get("root") or json_path.stem
    book_id = canonical_book_id(best_root)

    if book_id == "059-Tsukihime":
        raise ValueError("059-Tsukihime is managed by import_tsukihime_graph.py; skipping.")

    orig_records_raw = list(data.get("records") or [])
    orig_status_raw = list(data.get("status") or [])
    # Normalize baseline so conservation checks match emit.normalise semantics exactly
    orig_body_norm, orig_status_norm = emit.normalise(_strip_prior_compiled_artifacts(orig_records_raw))
    orig_chars = _text_char_count(orig_body_norm)

    title = str(data.get("title") or book_id).strip()
    engine = str(data.get("engine") or "").strip()
    orig_meta = {k: data[k] for k in EXTRA_META_KEYS if k in data}

    assets = load_cg_assets(book_id, assets_root=assets_root)
    payload = records_to_story_graph(
        book_id=book_id,
        title=title,
        engine=engine,
        records=orig_records_raw,
        status=orig_status_raw,
        assets=assets,
        orig_meta=orig_meta or None,
    )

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

    book = db.load_book(book_id)
    judgments_arg = None if (use_llm or check_dedup) else {}
    compiled_records, report = graph_compile.compile_book(
        book,
        db_path=db_path,
        use_llm=use_llm,
        judgments=judgments_arg,
    )

    new_body_norm, new_status_norm = emit.normalise(compiled_records)
    new_chars = _text_char_count(new_body_norm)

    if new_chars != orig_chars:
        raise RuntimeError(
            f"{best_root}: character conservation failed! orig={orig_chars} vs new={new_chars}"
        )
    if len(new_status_norm) != len(orig_status_raw):
        # Preserve original status count even if normalise dropped empty lines
        expected_status_len = len(emit.normalise([{"kind": "status", "text": s.get("text", "")} for s in orig_status_raw])[1])
        if len(new_status_norm) != expected_status_len:
            raise RuntimeError(
                f"{best_root}: status count mismatch! orig={expected_status_len} vs new={len(new_status_norm)}"
            )

    cover_val = report.get("cover") or data.get("cover") or None

    if write_json:
        out_path = emit.write_book(
            root=best_root,
            records=compiled_records,
            file=data.get("file") or "",
            codec=data.get("codec") or "",
            tag=data.get("tag") or None,
            title=data.get("title") or "",
            engine=engine,
            note=data.get("note") or "",
            cover=cover_val,
        )
        if orig_meta:
            written = json.loads(out_path.read_text(encoding="utf-8"))
            for k, v in orig_meta.items():
                written[k] = v
            out_path.write_text(json.dumps(written, ensure_ascii=False, indent=1), encoding="utf-8")

    return {
        "best_root": best_root,
        "book_id": book_id,
        "nodes": len(payload["nodes"]),
        "parts": len(payload["config"]["parts"]),
        "assets": len(assets),
        "cover": cover_val or "",
        "orig_chars": orig_chars,
        "new_chars": new_chars,
        "status_count": len(new_status_norm),
        "gallery_groups": report.get("gallery_stats", {}).get("total_groups", 0),
        "gallery_cgs": report.get("gallery_stats", {}).get("non_cover_assets", 0),
    }


def resolve_json_arg(arg: str) -> Path:
    p = Path(arg)
    if p.is_file():
        return p
    cand = RECORDS_DIR / (arg if arg.endswith(".json") else f"{arg}.json")
    if cand.is_file():
        return cand
    raise FileNotFoundError(f"Record JSON not found: {arg}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Migrate nitro_records JSONs into StoryGraphDB")
    parser.add_argument("books", nargs="+", help="Best root names or JSON paths")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="SQLite DB path")
    parser.add_argument("--assets-root", type=Path, default=CG_ASSETS_DIR, help="CG assets root dir")
    parser.add_argument("--use-llm", action="store_true", help="Enable branch_judger LLM checks")
    parser.add_argument("--check-dedup", action="store_true", help="Enable heuristic branch_judger checks")
    parser.add_argument("--no-write-json", action="store_true", help="Only import into SQLite, do not rewrite JSON")
    args = parser.parse_args(argv)

    results = []
    for b in args.books:
        jp = resolve_json_arg(b)
        res = migrate_one(
            jp,
            db_path=args.db,
            assets_root=args.assets_root,
            use_llm=args.use_llm,
            check_dedup=args.check_dedup,
            write_json=not args.no_write_json,
        )
        results.append(res)
        print(
            f"[OK] {res['best_root']} -> {res['book_id']}: "
            f"nodes={res['nodes']}, parts={res['parts']}, "
            f"cgs={res['gallery_cgs']} ({res['gallery_groups']} groups), "
            f"cover={'yes' if res['cover'] else 'no'}, "
            f"chars={res['new_chars']}/{res['orig_chars']}, status={res['status_count']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
