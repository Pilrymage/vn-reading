#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract Event CGs & Title Cover for 051-Rose Guns Days from arc.nsa / arc1.nsa."""
from __future__ import annotations

import io
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

from PIL import Image, ImageStat

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import engine_nsa as nsa  # noqa: E402
import engine_nscripter as NS  # noqa: E402

BOOK_ID = "051-Rose Guns Days"
DEFAULT_GAME_DIR = Path(r"F:\Galgame\_extract\051-Rose Guns Days\Rose Guns Days")
DEFAULT_OUT_DIR = REPO_ROOT / "data" / "cg_assets" / BOOK_ID

MAX_WIDTH = 1280
JPEG_QUALITY = 82
MIN_W = 400
MIN_H = 300

# Genuine story Event CGs & key scene illustrations in Rose Guns Days
CG_WHITELIST: dict[str, str] = {
    "bmp\\background\\etc\\wanrin.bmp": "往日回忆・四人合照",
    "bmp\\background\\etc\\keyf1.bmp": "基斯回想（其一）",
    "bmp\\background\\etc\\keyf2.bmp": "基斯回想（其二）",
    "bmp\\background\\etc\\keyf3.bmp": "基斯回想（其三）",
    "bmp\\background\\etc\\yuji_1.bmp": "祐司的回忆（其一）",
    "bmp\\background\\etc\\yuji_2.bmp": "祐司的回忆（其二）",
    "bmp\\background\\etc\\wing_1.bmp": "羽翼意象（其一）",
    "bmp\\background\\etc\\wing_2.bmp": "羽翼意象（其二）",
    "bmp\\background\\2012\\yasiki_301.bmp": "宅邸的肖像画",
    "bmp\\background\\etc\\senjo_1.bmp": "战场（其一）",
    "bmp\\background\\etc\\senjo_2.bmp": "战场（其二）",
    "bmp\\background\\etc\\senjo_3.bmp": "战场（其三）",
    "bmp\\background\\etc\\senjo_4.bmp": "战场（其四）",
    "bmp\\background\\etc\\rouya_1.bmp": "牢狱（其一）",
    "bmp\\background\\etc\\rouya_2.bmp": "牢狱（其二）",
    "bmp\\background\\etc\\rouya_3.bmp": "牢狱（其三）",
    "bmp\\background\\etc\\rouya_4.bmp": "牢狱（其四）",
    "bmp\\background\\etc\\map_1.bmp": "23番市地图",
    "bmp\\background\\etc\\sake_1.bmp": "酒桌特写",
    "bmp\\background\\etc\\chiku_1.bmp": "留声机特写",
    "bmp\\background\\etc\\tel_1.bmp": "电话（其一）",
    "bmp\\background\\etc\\tel_2.bmp": "电话（其二）",
    "bmp\\background\\etc\\syoyu.bmp": "酱油瓶特写",
    "bmp\\background\\efe\\different_spiral_1a.bmp": "异空间漩涡（其一）",
    "bmp\\background\\efe\\different_spiral_1b.bmp": "异空间漩涡（其二）",
}


def _norm(name: str) -> str:
    return name.replace("/", "\\").lstrip("\\").lower()


def _group_id(stem: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_]+", "_", stem.lower()).strip("_")
    m = re.match(r"^([a-z]+)[_-]?\d+[a-z]?$", s)
    if m:
        return m.group(1)
    m2 = re.match(r"^([a-z_]+?)\d+$", s)
    if m2:
        return m2.group(1).rstrip("_")
    return s or "cg"


def _is_blank(im: Image.Image) -> bool:
    small = im.resize((64, 64)) if (im.width > 64 or im.height > 64) else im
    return max(ImageStat.Stat(small).stddev) < 4.0


def _save_jpeg(raw: bytes, dst: Path) -> tuple[int, int] | None:
    im = Image.open(io.BytesIO(raw))
    im.load()
    try:
        if im.width < MIN_W or im.height < MIN_H:
            return None
        rgb = im.convert("RGB") if im.mode != "RGB" else im
        if _is_blank(rgb):
            return None
        if rgb.width > MAX_WIDTH:
            new_h = max(1, round(rgb.height * (MAX_WIDTH / rgb.width)))
            resample = getattr(Image, "Resampling", Image).LANCZOS
            rgb = rgb.resize((MAX_WIDTH, new_h), resample)
        dst.parent.mkdir(parents=True, exist_ok=True)
        rgb.save(dst, format="JPEG", quality=JPEG_QUALITY, optimize=True)
        return rgb.size
    finally:
        im.close()


def extract_rgd_cgs(
    game_dir: Path = DEFAULT_GAME_DIR,
    out_dir: Path = DEFAULT_OUT_DIR,
) -> dict[str, Any]:
    archives = [nsa.StandardNsa(p) for p in sorted(game_dir.glob("*.nsa"))]
    entry_map: dict[str, tuple[nsa.StandardNsa, nsa.NsaEntry]] = {}
    for arc in archives:
        for e in arc.entries:
            entry_map[_norm(e.name)] = (arc, e)

    out_dir.mkdir(parents=True, exist_ok=True)
    assets: list[dict[str, Any]] = []

    # Upgrade cover to real title screen (title2.bmp)
    cover_entry = entry_map.get("bmp\\title\\title2.bmp") or entry_map.get("bmp\\title\\title.bmp")
    if cover_entry:
        arc, e = cover_entry
        size = _save_jpeg(arc.read_entry(e), out_dir / "cover.jpg")
        if size:
            assets.append({
                "asset_id": "cover",
                "group_id": "cover",
                "variant_idx": 0,
                "rel_path": f"data/cg_assets/{BOOK_ID}/cover.jpg",
                "mime": "image/jpeg",
                "width": size[0],
                "height": size[1],
                "caption": f"{BOOK_ID} 封面",
                "is_cover": 1,
            })

    group_counts: dict[str, int] = defaultdict(int)
    cg_count = 0
    for norm_path in sorted(CG_WHITELIST):
        hit = entry_map.get(norm_path)
        if not hit:
            continue
        arc, e = hit
        stem = Path(norm_path).stem
        aid = re.sub(r"[^A-Za-z0-9_.-]+", "_", stem).strip("_.")
        dst_name = f"cg_{aid}.jpg"
        size = _save_jpeg(arc.read_entry(e), out_dir / dst_name)
        if not size:
            continue
        gid = _group_id(stem)
        v_idx = group_counts[gid]
        group_counts[gid] += 1
        cg_count += 1
        assets.append({
            "asset_id": aid,
            "group_id": gid,
            "variant_idx": v_idx,
            "rel_path": f"data/cg_assets/{BOOK_ID}/{dst_name}",
            "mime": "image/jpeg",
            "width": size[0],
            "height": size[1],
            "caption": CG_WHITELIST[norm_path],
            "is_cover": 0,
            "source_path": norm_path,
        })

    manifest = {
        "book_id": BOOK_ID,
        "candidates_total": len(CG_WHITELIST),
        "extracted_cgs": cg_count,
        "groups": len(group_counts),
        "has_cover": any(a["is_cover"] == 1 for a in assets),
        "cover": f"data/cg_assets/{BOOK_ID}/cover.jpg",
        "deferred_reason": "",
        "assets": assets,
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(f"{BOOK_ID}: extracted {cg_count} CGs across {len(group_counts)} groups")
    return manifest


if __name__ == "__main__":
    extract_rgd_cgs()
