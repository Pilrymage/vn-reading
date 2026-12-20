#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Extract the real Event CGs of 034-Flowers (FLOWERS 秋篇, IGA engine).

The CG art is not loose: it lives inside the two IGA0 archives shipped next
to script.iga --
    bgimage.iga   237 entries, 655 MB  (backgrounds, event pictures, cut-ins)
    fgimage.iga  2117 entries, 409 MB  (character sprites + some event pics)

Only the illustration families are event pictures; backgrounds (bg*),
chapter title cards (chapter*), eye-catches (eye*), tachie sprites
(f/s/a/u/t_*) and the pure fade plates (black.bmp / mono_bg.bmp) are not
CGs.  The script displays them with the image opcodes (0x040F / 0x0412 /
0x049C / 0x04B4 ...), so the asset ids written here are exactly the
resource stems the script uses, and import_flowers_graph.py can mount them
at their real display offset.

Output:
    data/cg_assets/034-Flowers/cg/<stem>.jpg     (RGB JPEG q85, max 1280 px)
    data/cg_assets/034-Flowers/manifest.json     (cover preserved)
"""
from __future__ import annotations

import argparse
import io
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

from engine_iga import IgaArchive  # noqa: E402

BOOK_ID = "034-Flowers"
GAME_DIR = Path(r"F:\Galgame\_extract\034-Flowers\FLOWERS 秋篇")
ARCHIVES = ("bgimage.iga", "fgimage.iga")
OUT_DIR = REPO_ROOT / "data" / "cg_assets" / BOOK_ID
CG_DIR_NAME = "cg"
MIN_BYTES = 65536          # the 4 kB PNGs in fgimage are UI overlays, not art
CG_PREFIXES = ("ev", "cut")


def _group_id(stem: str) -> str:
    """ev14d1_00 -> ev14d1, ev02a__ -> ev02a, cut01a_sc -> cut01a."""
    m = re.match(r"^((?:ev|cut)\d+[a-z]?)", stem)
    return m.group(1) if m else stem


def _caption(stem: str) -> str:
    kind = "事件插画" if stem.startswith("ev") else "过场插画"
    return f"FLOWERS 秋篇 · {kind}（{stem}）"


def collect(archives=ARCHIVES, game_dir: Path = GAME_DIR) -> dict[str, tuple[str, int]]:
    """Return {stem: (archive_name, entry_index)} for every CG candidate."""
    found: dict[str, tuple[str, int]] = {}
    for arc_name in archives:
        path = game_dir / arc_name
        if not path.is_file():
            continue
        arc = IgaArchive(path)
        for e in arc.entries:
            low = e["name"].lower()
            if not low.endswith((".bmp", ".png")):
                continue
            stem = low.rsplit(".", 1)[0]
            if not stem.startswith(CG_PREFIXES):
                continue
            if e["size"] < MIN_BYTES:
                continue
            found.setdefault(stem, (arc_name, e["index"]))
    return found


def _load(arc_name: str, index: int, game_dir: Path = GAME_DIR) -> Image.Image:
    arc = IgaArchive(game_dir / arc_name)
    entry = next(e for e in arc.entries if e["index"] == index)
    return Image.open(io.BytesIO(arc.read(entry))).convert("RGB")


def extract_cgs(out_dir: Path = OUT_DIR, max_width: int = 1280) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    cg_dir = out_dir / CG_DIR_NAME
    cg_dir.mkdir(parents=True, exist_ok=True)

    manifest_path = out_dir / "manifest.json"
    old = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    cover_entry = next((a for a in old.get("assets") or [] if a.get("is_cover")), None)
    if cover_entry is None:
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

    cand = collect()
    assets: list[dict[str, Any]] = [cover_entry]
    resample = getattr(Image, "Resampling", Image).LANCZOS
    biggest = 0
    for stem in sorted(cand):
        arc_name, index = cand[stem]
        im = _load(arc_name, index)
        if im.width > max_width:
            nh = max(1, round(im.height * (max_width / im.width)))
            im = im.resize((max_width, nh), resample)
        rel = f"data/cg_assets/{BOOK_ID}/{CG_DIR_NAME}/{stem}.jpg"
        target = REPO_ROOT / rel
        im.save(target, "JPEG", quality=85, optimize=True)
        biggest = max(biggest, target.stat().st_size)
        assets.append({
            "asset_id": stem,
            "group_id": _group_id(stem),
            "variant_idx": 0,
            "rel_path": rel,
            "mime": "image/jpeg",
            "width": im.width,
            "height": im.height,
            "caption": _caption(stem),
            "is_cover": 0,
        })

    manifest = {
        "book_id": BOOK_ID,
        "candidates_total": len(cand),
        "extracted_cgs": len(assets) - 1,
        "groups": len({a["group_id"] for a in assets if not a.get("is_cover")}),
        "has_cover": True,
        "cover": cover_entry["rel_path"],
        "deferred_reason": "",
        "cgs": [],
        "assets": assets,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                             encoding="utf-8")
    manifest["_biggest"] = biggest
    return manifest


def main() -> int:
    ap = argparse.ArgumentParser(description="Extract Event CGs for 034-Flowers")
    ap.add_argument("--out-dir", type=Path, default=OUT_DIR)
    args = ap.parse_args()
    m = extract_cgs(args.out_dir)
    total = sum((REPO_ROOT / a["rel_path"]).stat().st_size
                for a in m["assets"] if not a.get("is_cover"))
    print(f"{BOOK_ID}: {m['extracted_cgs']} CGs in {m['groups']} groups from "
          f"{m['candidates_total']} candidates, {total / 1048576:.1f} MB, "
          f"largest {m['_biggest'] / 1024:.0f} kB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
