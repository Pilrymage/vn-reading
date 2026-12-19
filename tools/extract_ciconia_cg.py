#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract Event CG assets for 033-Ciconia from arc.nsa into data/cg_assets/033-Ciconia/."""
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

BOOK_ID = "033-Ciconia"
DEFAULT_GAME_DIR = Path(r"F:\Galgame\_extract\033-Ciconia\Ciconia When They Cry Phase 1")
DEFAULT_OUT_DIR = REPO_ROOT / "data" / "cg_assets" / BOOK_ID

MAX_WIDTH = 1280
JPEG_QUALITY = 82
MIN_W = 400
MIN_H = 300

# Event CG / special scene illustration path prefixes inside arc.nsa
CG_PREFIXES = (
    "bmp\\background\\ivent\\",
    "bmp\\background\\image\\",
    "bmp\\background\\monpa\\",
    "bmp\\background\\kaibou\\",
    "bmp\\background\\drone\\",
    "bmp\\background\\tikajikken\\",
    "bmp\\background\\yakei\\battle",
    "bmp\\background\\efe\\battle.jpg",
    "bmp\\background\\efe\\chess.jpg",
    "bmp\\background\\efe\\droom",
    "bmp\\background\\efe\\tokei.jpg",
)

EXCLUDE_SUBSTR = ("_tmp", "end_p1", "thumbs.db")

PREFIX_CAPTIONS = {
    "ivent": "剧情插画",
    "image": "意象插画",
    "monpa": "Monster Party 插画",
    "kaibou": "地下解剖室插画",
    "drone": "无人机群插画",
    "tikajikken": "地下实验设施插画",
    "battle": "空降机兵战斗分镜",
    "chess": "棋局意象插画",
    "droom": "异空间场景插画",
    "tokei": "时钟特写",
}


def _norm(name: str) -> str:
    return name.replace("/", "\\").lstrip("\\").lower()


def _is_cg_entry(norm_name: str) -> bool:
    if not norm_name.endswith((".jpg", ".jpeg", ".png", ".bmp")):
        return False
    if any(x in norm_name for x in EXCLUDE_SUBSTR):
        return False
    return any(norm_name.startswith(p) for p in CG_PREFIXES)


def _group_id(stem: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_]+", "_", stem.lower()).strip("_")
    s = re.sub(r"^_+(\d+)", r"\1", s)
    m = re.match(r"^([a-z]+_?\d+)[a-z]+$", s)
    if m:
        return m.group(1)
    return s or "cg"


def _caption_for(norm_name: str, stem: str) -> str:
    low = stem.lower().lstrip("_")
    for k, label in PREFIX_CAPTIONS.items():
        if k in norm_name or low.startswith(k):
            return f"{label} ({stem})"
    return f"剧情插画 ({stem})"


def _is_blank(im: Image.Image) -> bool:
    small = im.resize((64, 64)) if (im.width > 64 or im.height > 64) else im
    return max(ImageStat.Stat(small).stddev) < 4.0


def _trans_ratio(im: Image.Image) -> float:
    if im.mode not in ("RGBA", "LA") and not (im.mode == "P" and "transparency" in im.info):
        return 0.0
    rgba = im if im.mode == "RGBA" else im.convert("RGBA")
    small = rgba.resize((64, 64)) if (rgba.width > 64 or rgba.height > 64) else rgba
    hist = small.getchannel("A").histogram()
    return sum(hist[:128]) / max(1, small.width * small.height)


def _save_jpeg(raw: bytes, dst: Path) -> tuple[int, int] | None:
    im = Image.open(io.BytesIO(raw))
    im.load()
    try:
        if im.width < MIN_W or im.height < MIN_H:
            return None
        if _trans_ratio(im) > 0.25:
            return None
        if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
            rgba = im if im.mode == "RGBA" else im.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (16, 16, 16))
            bg.paste(rgba, mask=rgba.split()[3])
            rgb = bg
        elif im.mode != "RGB":
            rgb = im.convert("RGB")
        else:
            rgb = im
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


def extract_ciconia_cgs(
    game_dir: Path = DEFAULT_GAME_DIR,
    out_dir: Path = DEFAULT_OUT_DIR,
) -> dict[str, Any]:
    arc = nsa.StandardNsa(game_dir / "arc.nsa")
    out_dir.mkdir(parents=True, exist_ok=True)

    assets: list[dict[str, Any]] = []
    cover_path = out_dir / "cover.jpg"
    if cover_path.is_file():
        with Image.open(cover_path) as cim:
            cw, ch = cim.size
        assets.append({
            "asset_id": "cover",
            "group_id": "cover",
            "variant_idx": 0,
            "rel_path": f"data/cg_assets/{BOOK_ID}/cover.jpg",
            "mime": "image/jpeg",
            "width": cw,
            "height": ch,
            "caption": f"{BOOK_ID} 封面",
            "is_cover": 1,
        })

    entries = [e for e in arc.entries if _is_cg_entry(_norm(e.name))]
    entries.sort(key=lambda e: _norm(e.name))

    group_counts: dict[str, int] = defaultdict(int)
    seen_ids: set[str] = {"cover"}
    cg_count = 0

    for e in entries:
        norm = _norm(e.name)
        stem = Path(norm).stem
        aid = re.sub(r"[^A-Za-z0-9_.-]+", "_", stem).strip("_.") or "cg"
        if aid in seen_ids:
            aid = f"{aid}_{cg_count}"
        seen_ids.add(aid)

        dst_name = f"cg_{aid}.jpg"
        dst_path = out_dir / dst_name
        size = _save_jpeg(arc.read_entry(e), dst_path)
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
            "caption": _caption_for(norm, stem),
            "is_cover": 0,
            "source_path": norm,
        })

    manifest = {
        "book_id": BOOK_ID,
        "candidates_total": len(entries),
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
    extract_ciconia_cgs()
