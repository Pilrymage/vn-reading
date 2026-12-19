#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract Event CGs & Title Covers for Higanbana 1 (052) and Higanbana 2 (52001)."""
from __future__ import annotations

import argparse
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

MAX_WIDTH = 1280
JPEG_QUALITY = 82
MIN_W = 400
MIN_H = 300

COMMON_CG_WHITELIST: dict[str, str] = {
    "bmp\\background\\efe\\e002.bmp": "泪水特写",
    "bmp\\background\\efe\\e005.bmp": "红瞳注视（其一）",
    "bmp\\background\\efe\\e006.bmp": "红瞳注视（其二）",
    "bmp\\background\\efe\\e007.bmp": "红瞳注视（其三）",
    "bmp\\background\\efe\\e008.bmp": "嘲笑特写（其一）",
    "bmp\\background\\efe\\e009.bmp": "嘲笑特写（其二）",
    "bmp\\background\\efe\\e010.bmp": "嘲笑特写（其三）",
    "bmp\\background\\efe\\e013.bmp": "彼岸花",
    "bmp\\background\\efe\\e014.bmp": "血迹（其一）",
    "bmp\\background\\efe\\e015.bmp": "血迹（其二）",
    "bmp\\background\\efe\\e017.bmp": "伸出的鬼手",
    "bmp\\background\\efe\\e018.bmp": "暗之力（其一）",
    "bmp\\background\\efe\\e019.bmp": "暗之力（其二）",
    "bmp\\background\\efe\\e020.bmp": "袭来的黑影",
    "bmp\\background\\efe\\e022.bmp": "章节暗幕插画",
    "bmp\\background\\efe\\photo1.bmp": "旧照片（其一）",
    "bmp\\background\\efe\\photo2.bmp": "旧照片（其二）",
    "bmp\\background\\efe\\photo3.bmp": "旧照片（其三）",
    "bmp\\background\\efe\\note1.bmp": "漂流瓶中的字条",
    "bmp\\background\\efe\\book1.bmp": "笔记与日记",
    "bmp\\background\\efe\\bite.bmp": "噬咬特写",
    "bmp\\background\\efe\\azami1.bmp": "蓟花（其一）",
    "bmp\\background\\efe\\azami2.bmp": "蓟花（其二）",
    "bmp\\background\\efe\\azami4.bmp": "蓟花（其三）",
    "bmp\\background\\efe\\mahou_01.bmp": "魔法阵（其一）",
    "bmp\\background\\efe\\mahou_02.bmp": "魔法阵（其二）",
    "bmp\\background\\efe\\happy_photo.bmp": "终章全员合照「またね！」",
    "bmp\\background\\efe\\different_spiral_1a.bmp": "碎片空间漩涡（其一）",
    "bmp\\background\\efe\\different_spiral_1b.bmp": "碎片空间漩涡（其二）",
    "bmp\\background\\school\\hoken_05.bmp": "保健室的人偶",
    "bmp\\background\\school\\toire_06.bmp": "厕所的纸条",
    "bmp\\background\\school\\kaiga_01.bmp": "美术室的画作（其一）",
    "bmp\\background\\school\\kaiga_02.bmp": "美术室的画作（其二）",
    "bmp\\background\\school\\ningyou_02.bmp": "校舍人偶",
}

BOOKS = {
    "052": (
        "052-Higanbana no Saku Yoru ni",
        Path(r"F:\Galgame\_extract\052-Higanbana no Saku Yoru ni\彼岸花盛开之夜 第一夜"),
    ),
    "52001": (
        "52001-Higanbana no Saku Yoru ni - Dai Ni Ya",
        Path(r"F:\Galgame\_extract\52001-Higanbana no Saku Yoru ni - Dai Ni Ya\彼岸花盛开之夜 第二夜"),
    ),
}


def _norm(name: str) -> str:
    return name.replace("/", "\\").lstrip("\\").lower()


def _group_id(stem: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_]+", "_", stem.lower()).strip("_")
    if s.startswith("e0"):
        num = int(s[1:]) if s[1:].isdigit() else 0
        if 2 <= num <= 4:
            return "e_tear"
        if 5 <= num <= 7:
            return "e_eye"
        if 8 <= num <= 10:
            return "e_smirk"
        if 14 <= num <= 16:
            return "e_blood"
        if 18 <= num <= 19:
            return "e_dark"
    m = re.match(r"^([a-z_]+?)_?\d+[a-z]?$", s)
    if m and len(m.group(1)) >= 2:
        return m.group(1).rstrip("_")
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


def extract_for_book(book_id: str, game_dir: Path) -> dict[str, Any]:
    out_dir = REPO_ROOT / "data" / "cg_assets" / book_id
    out_dir.mkdir(parents=True, exist_ok=True)

    archives = [nsa.StandardNsa(p) for p in sorted(game_dir.glob("*.nsa"))]
    entry_map: dict[str, tuple[nsa.StandardNsa, nsa.NsaEntry]] = {}
    for arc in archives:
        for e in arc.entries:
            entry_map[_norm(e.name)] = (arc, e)

    assets: list[dict[str, Any]] = []
    cover_entry = entry_map.get("bmp\\title\\title2.bmp") or entry_map.get("bmp\\title\\title.bmp")
    if cover_entry:
        arc, e = cover_entry
        size = _save_jpeg(arc.read_entry(e), out_dir / "cover.jpg")
        if size:
            assets.append({
                "asset_id": "cover",
                "group_id": "cover",
                "variant_idx": 0,
                "rel_path": f"data/cg_assets/{book_id}/cover.jpg",
                "mime": "image/jpeg",
                "width": size[0],
                "height": size[1],
                "caption": f"{book_id} 封面",
                "is_cover": 1,
            })

    group_counts: dict[str, int] = defaultdict(int)
    cg_count = 0
    for norm_path in sorted(COMMON_CG_WHITELIST):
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
            "rel_path": f"data/cg_assets/{book_id}/{dst_name}",
            "mime": "image/jpeg",
            "width": size[0],
            "height": size[1],
            "caption": COMMON_CG_WHITELIST[norm_path],
            "is_cover": 0,
            "source_path": norm_path,
        })

    manifest = {
        "book_id": book_id,
        "candidates_total": len(COMMON_CG_WHITELIST),
        "extracted_cgs": cg_count,
        "groups": len(group_counts),
        "has_cover": any(a["is_cover"] == 1 for a in assets),
        "cover": f"data/cg_assets/{book_id}/cover.jpg",
        "deferred_reason": "",
        "assets": assets,
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(f"{book_id}: extracted {cg_count} CGs across {len(group_counts)} groups")
    return manifest


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", choices=["052", "52001", "all"], default="all")
    args = ap.parse_args()
    keys = ["052", "52001"] if args.book == "all" else [args.book]
    for k in keys:
        bid, gdir = BOOKS[k]
        extract_for_book(bid, gdir)


if __name__ == "__main__":
    main()
