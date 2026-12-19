#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Extract Event CGs (`ev*`) from 024-Himawari `image.int` / `update02.int` into `data/cg_assets/024-Himawari/cg/`.

Reads `update02.int` `.cst` scripts to collect all referenced `ev*` stems (plus
all `ev*` HG-3 assets in `image.int` / `update02.int`), decodes HG-3 blobs,
converts to RGB JPEG (max width 1280px, quality=85), preserves `cover.jpg`,
and updates `data/cg_assets/024-Himawari/manifest.json`.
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

import cs2_common as C  # noqa: E402

BOOK_ID = "024-Himawari"
DEFAULT_GAME_DIR = Path(r"F:\Galgame\_extract\024-Himawari\Himawari - The Sunflower -")
DEFAULT_OUT_DIR = REPO_ROOT / "data" / "cg_assets" / BOOK_ID


def _cg_group_id(stem: str) -> str:
    m = re.match(r"^(evp?\d+)", stem.lower())
    return m.group(1) if m else stem.lower()


def _collect_referenced_evs(update02_path: Path) -> set[str]:
    _enc, _fk, ents = C.read_kif_index(update02_path)
    raw = update02_path.read_bytes()
    refs: set[str] = set()
    for e in ents:
        nm = e["name_raw"].decode("cp932", "replace").lower()
        if not nm.endswith(".cst"):
            continue
        body = C.split_cst(raw[e["off"] : e["off"] + e["len"]])
        if not body:
            continue
        for t, c in C.scan_cst_records(body):
            if t != C.T_CMD:
                continue
            s = c.decode("gbk", "ignore").strip()
            toks = s.split()
            if len(toks) >= 3 and toks[0].lower() in ("bg", "eg", "cg"):
                arg = toks[2].split("#")[0].lower()
                if arg.startswith("ev"):
                    refs.add(arg)
    return refs


def extract_all(
    game_dir: Path = DEFAULT_GAME_DIR,
    out_dir: Path = DEFAULT_OUT_DIR,
    max_width: int = 1280,
    quality: int = 85,
    overwrite: bool = False,
) -> dict[str, Any]:
    update02_path = game_dir / "update02.int"
    image_path = game_dir / "image.int"
    if not image_path.is_file():
        raise FileNotFoundError(f"image.int not found: {image_path}")

    refs = _collect_referenced_evs(update02_path)

    # Index image.int
    _enc, fk, ents_img = C.read_kif_index(image_path)
    img_entries: dict[str, dict[str, Any]] = {}
    for e in ents_img[1:]:
        if not e["ok"]:
            continue
        nm = C.decode_kif_name_by_ext(e["name_raw"], "hg3").lower()
        if nm.endswith(".hg3"):
            stem = nm[:-4]
            if stem.startswith("ev"):
                img_entries[stem] = e

    # Index update02.int (overrides if any)
    _enc2, _fk2, ents_u2 = C.read_kif_index(update02_path)
    u2_entries: dict[str, dict[str, Any]] = {}
    for e in ents_u2:
        nm = e["name_raw"].decode("cp932", "replace").lower()
        if nm.endswith(".hg3"):
            stem = nm[:-4]
            if stem.startswith("ev"):
                u2_entries[stem] = e

    wanted = sorted((refs & (set(img_entries) | set(u2_entries))) or set(img_entries))
    cg_dir = out_dir / "cg"
    cg_dir.mkdir(parents=True, exist_ok=True)
    cover_entry = C.load_cover_asset(out_dir, BOOK_ID, REPO_ROOT)
    assets: list[dict[str, Any]] = [cover_entry]

    group_counts: dict[str, int] = {}
    u2_raw = update02_path.read_bytes() if u2_entries else b""
    with image_path.open("rb") as fh:
        for stem in wanted:
            dst = cg_dir / f"{stem}.jpg"
            if not overwrite and dst.is_file() and dst.stat().st_size > 0:
                from PIL import Image

                with Image.open(dst) as im:
                    w, h = im.size
            else:
                if stem in u2_entries:
                    e = u2_entries[stem]
                    raw_hg3 = u2_raw[e["off"] : e["off"] + e["len"]]
                else:
                    e = img_entries[stem]
                    fh.seek(e["off"])
                    raw_hg3 = C.fast_bf_decrypt(fh.read(e["len"]), fk)
                im, _meta = C.decode_hg3(raw_hg3)
                if im.width < 400 or im.height < 300:
                    continue
                w, h = C.save_rgb_jpeg(im, dst, max_width=max_width, quality=quality)

            gid = _cg_group_id(stem)
            vidx = group_counts.get(gid, 0)
            group_counts[gid] = vidx + 1
            rel_path = dst.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
            assets.append({
                "asset_id": stem,
                "group_id": gid,
                "variant_idx": vidx,
                "rel_path": rel_path,
                "mime": "image/jpeg",
                "width": w,
                "height": h,
                "caption": f"向日葵：天空鹅卵石 · 事件插画 {stem}",
                "is_cover": 0,
            })

    manifest = {
        "book_id": BOOK_ID,
        "candidates_total": len(wanted),
        "extracted_cgs": len(assets) - 1,
        "groups": len(group_counts),
        "has_cover": True,
        "cover": cover_entry["rel_path"],
        "deferred_reason": "",
        "assets": assets,
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Extracted {manifest['extracted_cgs']} CGs ({manifest['groups']} groups) -> {out_dir}")
    return manifest


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--game-dir", type=Path, default=DEFAULT_GAME_DIR)
    ap.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    ap.add_argument("--overwrite", action="store_true")
    args = ap.parse_args()
    extract_all(args.game_dir, args.out_dir, overwrite=args.overwrite)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
