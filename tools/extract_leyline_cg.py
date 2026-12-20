#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Extract canonical Event CGs (EV + SD, one per group) for 031-Leyline.

Reads SoftPal `ev.pac` and `sd.pac` (`GE \x00` method-3 PGD images) from:
  F:\Galgame\_extract\031-Leyline\時計仕掛けのレイライン-黄昏時の境界線-\
decodes each canonical group representative (e.g. `EV001A.PGD`, `SD001A.PGD`, ...),
converts to RGB JPEG (`quality=85`, max width 1280px) under:
  data/cg_assets/031-Leyline/cg/
and updates `manifest.json` while preserving `cover.jpg`.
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
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from engine_pac import PacArchive  # noqa: E402
from extract_majokoi_cg import unpack_pgd_ge3  # noqa: E402

BOOK_ID = "031-Leyline"
DEFAULT_GAME_DIR = Path(
    r"F:\Galgame\_extract\031-Leyline\時計仕掛けのレイライン-黄昏時の境界線-"
)
DEFAULT_OUT_DIR = REPO_ROOT / "data" / "cg_assets" / BOOK_ID


def _cg_group_id(stem: str) -> str:
    m = re.match(r"^((?:ev|sd)\d+)", stem.lower())
    return m.group(1) if m else stem.lower()


def extract_cgs(game_dir: Path, out_dir: Path, max_width: int = 1280) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    cg_dir = out_dir / "cg"
    cg_dir.mkdir(parents=True, exist_ok=True)

    manifest_path = out_dir / "manifest.json"
    old_manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    cover_entry = next((a for a in old_manifest.get("assets") or [] if a.get("is_cover")), None)
    if not cover_entry:
        cover_path = out_dir / "cover.jpg"
        with Image.open(cover_path) as cim:
            cw, ch = cim.size
        cover_entry = {
            "asset_id": "cover",
            "group_id": "cover",
            "variant_idx": 0,
            "rel_path": f"data/cg_assets/{BOOK_ID}/cover.jpg",
            "mime": "image/jpeg",
            "width": cw,
            "height": ch,
            "caption": f"{BOOK_ID} 封面",
            "is_cover": 1,
        }

    sources: list[tuple[PacArchive, str]] = []
    by_group: dict[str, list[tuple[PacArchive, str]]] = {}
    total_candidates = 0
    for pac_name in ("ev.pac", "sd.pac"):
        arc = PacArchive(game_dir / pac_name)
        for e in arc.entries:
            if not e.name.upper().endswith(".PGD"):
                continue
            total_candidates += 1
            stem = Path(e.name).stem.lower()
            gid = _cg_group_id(stem)
            by_group.setdefault(gid, []).append((arc, e.name))
            sources.append((arc, e.name))

    assets: list[dict[str, Any]] = [cover_entry]
    resample = getattr(Image, "Resampling", Image).LANCZOS

    for gid in sorted(by_group):
        members = sorted(
            by_group[gid],
            key=lambda item: (0 if Path(item[1]).stem.lower().endswith("a") else 1, item[1].lower()),
        )
        arc, chosen = members[0]
        aid = Path(chosen).stem.lower()
        im = unpack_pgd_ge3(arc.read(chosen))
        if im.width > max_width:
            nh = max(1, round(im.height * (max_width / im.width)))
            im = im.resize((max_width, nh), resample)
        rel_path = f"data/cg_assets/{BOOK_ID}/cg/{aid}.jpg"
        im.save(REPO_ROOT / rel_path, "JPEG", quality=85, optimize=True)
        kind_label = "SDイベントCG" if aid.startswith("sd") else "イベントCG"
        assets.append({
            "asset_id": aid,
            "group_id": gid,
            "variant_idx": 0,
            "rel_path": rel_path,
            "mime": "image/jpeg",
            "width": im.width,
            "height": im.height,
            "caption": f"時計仕掛けのレイライン · {kind_label}（{aid}）",
            "is_cover": 0,
        })

    manifest = {
        "book_id": BOOK_ID,
        "candidates_total": total_candidates,
        "extracted_cgs": len(assets) - 1,
        "groups": len(by_group),
        "has_cover": True,
        "cover": cover_entry["rel_path"],
        "deferred_reason": "",
        "assets": assets,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def main() -> int:
    ap = argparse.ArgumentParser(description="Extract Event CGs for 031-Leyline")
    ap.add_argument("--game-dir", type=Path, default=DEFAULT_GAME_DIR)
    ap.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    args = ap.parse_args()

    manifest = extract_cgs(args.game_dir, args.out_dir)
    print(
        f"{BOOK_ID}: extracted {manifest['extracted_cgs']} CGs "
        f"({manifest['groups']} groups from {manifest['candidates_total']} candidates)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
