#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Extract all 72 base Event CGs (58 ev* + 14 sd*) for 094-Atri My Dear Moments.

Reads the clean, unencrypted non-Steam KiriKiriZ archive:
  F:\Galgame\_extract\094-Atri My Dear Moments_nonsteam\unpacked\ATRI -My Dear Moments-\vol1.xp3
(plus bgimage.xp3 in the same directory to composite transparent SD CGs over their
canonical backgrounds from cglist_10.csv), converts to RGB JPEG (max width 1280px,
quality=85) under data/cg_assets/094-Atri My Dear Moments/cg/, and updates manifest.json
preserving cover.jpg.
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

import engine_kirikiri_xp3z as xp3z  # noqa: E402
from engine_cxdec_psb import Psb  # noqa: E402

BOOK_ID = "094-Atri My Dear Moments"
DEFAULT_VOL1 = Path(
    r"F:\Galgame\_extract\094-Atri My Dear Moments_nonsteam\unpacked\ATRI -My Dear Moments-\vol1.xp3"
)
DEFAULT_OUT_DIR = REPO_ROOT / "data" / "cg_assets" / BOOK_ID

# Fallback SD CG -> background stem mapping (matches cglist_10.csv)
SD_BG_FALLBACK: dict[str, str] = {
    "sd001": "bg001n",
    "sd002": "bg004",
    "sd003": "bg002n",
    "sd004": "bg002n",
    "sd005": "bg017b",
    "sd006": "bg005n2",
}


def _decode_krkr_text(raw: bytes) -> str:
    """Decode KiriKiri mode-1 obfuscated UTF-16LE text (0xFE 0xFE 0x01 0xFF 0xFE)."""
    if raw[:5] == b"\xfe\xfe\x01\xff\xfe":
        dec = bytearray()
        for i in range(5, len(raw) - 1, 2):
            c = raw[i] | (raw[i + 1] << 8)
            c = ((c & 0xAAAA) >> 1) | ((c & 0x5555) << 1)
            dec.extend(c.to_bytes(2, "little"))
        return dec.decode("utf-16-le", "replace")
    if raw[:2] == b"\xff\xfe":
        return raw[2:].decode("utf-16-le", "replace")
    return raw.decode("utf-8", "replace")


def _parse_sd_bg_map(vol1_path: Path, entries: dict[str, dict[str, Any]]) -> dict[str, str]:
    """Parse SD CG -> background image stem from cglist_10.csv if available."""
    mapping = dict(SD_BG_FALLBACK)
    if "cglist_10.csv" not in entries:
        return mapping
    csv_text = _decode_krkr_text(xp3z.read_entry(vol1_path, entries["cglist_10.csv"]))
    for line in csv_text.splitlines():
        for cell in line.split(","):
            cell = cell.strip()
            if "|" in cell and cell.lower().startswith("sd"):
                parts = cell.split("|")
                if len(parts) >= 2 and parts[0].strip().lower().startswith("sd") and parts[1].strip():
                    sd_stem = parts[0].strip().lower()
                    bg_stem = parts[1].strip().lower()
                    mapping[sd_stem] = bg_stem
    return mapping


def _cg_group_id(stem: str) -> str:
    """Strip trailing variant letter: ev000a -> ev000, sd001a -> sd001."""
    m = re.match(r"^((?:ev|sd)\d+)[a-z]*$", stem.lower())
    return m.group(1) if m else stem.lower()


def _variant_idx(stem: str) -> int:
    m = re.match(r"^(?:ev|sd)\d+([a-z])$", stem.lower())
    if not m:
        return 0
    return ord(m.group(1)) - ord("a")


def _collect_scn_titles(vol1_path: Path, entries: dict[str, dict[str, Any]]) -> dict[str, str]:
    """Map base CG stem -> first Simplified Chinese scene title where it appears."""
    sc_titles: dict[str, str] = {}
    scns = sorted(k for k in entries if k.lower().endswith(".scn"))
    for name in scns:
        raw = xp3z.read_entry(vol1_path, entries[name])
        psb = Psb(raw)
        root = psb.parse(psb.entrypoint)[0]
        for s in root.get("scenes") or []:
            title_arr = s.get("title")
            scene_zh = ""
            if isinstance(title_arr, list) and len(title_arr) > 2 and title_arr[2]:
                scene_zh = str(title_arr[2]).strip()
            for t in s.get("texts") or []:
                if len(t) >= 6 and isinstance(t[5], dict):
                    for item in t[5].get("data") or []:
                        if isinstance(item, list) and len(item) >= 3 and isinstance(item[2], dict):
                            if item[1] == "event":
                                img = ((item[2].get("redraw") or {}).get("imageFile") or {}).get("file")
                                if img and img.lower().startswith(("ev", "sd")):
                                    il = img.lower()
                                    base = il[:-1] if il.endswith("l") else il
                                    if base not in sc_titles and scene_zh:
                                        sc_titles[base] = scene_zh
    return sc_titles


def _make_caption(stem: str, scene_titles: dict[str, str]) -> str:
    gid = _cg_group_id(stem)
    kind_label = "Q版事件插画" if stem.startswith("sd") else "事件插画"
    scene_zh = scene_titles.get(stem) or ""
    if not scene_zh:
        for k, v in scene_titles.items():
            if _cg_group_id(k) == gid:
                scene_zh = v
                break
    if scene_zh:
        return f"亚托莉 · {scene_zh}（{kind_label} {stem}）"
    return f"亚托莉 · {kind_label} {stem}"


def _composite_sd(im: Image.Image, bg_raw: bytes | None) -> Image.Image:
    """Composite transparent SD CG over its background image (or light canvas)."""
    fg = im.convert("RGBA")
    if bg_raw is not None:
        with Image.open(io.BytesIO(bg_raw)) as bg_im:
            bg = bg_im.convert("RGBA")
            if bg.size != fg.size:
                if bg.width > fg.width and bg.height == fg.height:
                    left = (bg.width - fg.width) // 2
                    bg = bg.crop((left, 0, left + fg.width, fg.height))
                else:
                    resample = getattr(Image, "Resampling", Image).LANCZOS
                    bg = bg.resize(fg.size, resample)
            bg.alpha_composite(fg)
            return bg.convert("RGB")
    canvas = Image.new("RGBA", fg.size, (248, 246, 242, 255))
    canvas.alpha_composite(fg)
    return canvas.convert("RGB")


def _to_rel_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def extract_all(
    vol1_path: Path = DEFAULT_VOL1,
    out_dir: Path = DEFAULT_OUT_DIR,
    max_width: int = 1280,
    quality: int = 85,
    overwrite: bool = False,
) -> dict[str, Any]:
    if not vol1_path.is_file():
        raise FileNotFoundError(f"vol1.xp3 not found: {vol1_path}")

    vol1_entries = {e["name"]: e for e in xp3z.read_index(vol1_path)}
    bgimage_path = vol1_path.parent / "bgimage.xp3"
    bg_entries: dict[str, dict[str, Any]] = {}
    if bgimage_path.is_file():
        bg_entries = {e["name"].lower(): e for e in xp3z.read_index(bgimage_path)}

    sd_bg_map = _parse_sd_bg_map(vol1_path, vol1_entries)
    scene_titles = _collect_scn_titles(vol1_path, vol1_entries)

    # Identify base ev* and sd* CGs (exclude thum_* and *l.* 4K/pan duplicates)
    targets: list[tuple[str, dict[str, Any]]] = []
    for name in sorted(vol1_entries):
        nl = name.lower()
        if nl.startswith("thum_") or not nl.endswith((".png", ".jpg", ".webp")):
            continue
        stem = nl.rsplit(".", 1)[0]
        if (stem.startswith("ev") or stem.startswith("sd")) and not stem.endswith("l"):
            targets.append((stem, vol1_entries[name]))

    cg_dir = out_dir / "cg"
    cg_dir.mkdir(parents=True, exist_ok=True)

    # Load existing manifest to preserve cover.jpg
    manifest_path = out_dir / "manifest.json"
    cover_entry: dict[str, Any] | None = None
    if manifest_path.is_file():
        old_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for a in old_manifest.get("assets") or []:
            if a.get("is_cover") or a.get("asset_id") == "cover":
                cover_entry = dict(a)
                break

    if cover_entry is None:
        cover_path = out_dir / "cover.jpg"
        cw, ch = (600, 900)
        if cover_path.is_file():
            with Image.open(cover_path) as cim:
                cw, ch = cim.size
        cover_entry = {
            "asset_id": "cover",
            "group_id": "cover",
            "variant_idx": 0,
            "rel_path": _to_rel_path(cover_path),
            "mime": "image/jpeg",
            "width": cw,
            "height": ch,
            "caption": f"{BOOK_ID} 封面",
            "is_cover": 1,
        }

    assets: list[dict[str, Any]] = [cover_entry]
    groups: set[str] = set()
    extracted_count = 0

    for stem, entry in targets:
        dst_path = cg_dir / f"{stem}.jpg"
        if not overwrite and dst_path.is_file() and dst_path.stat().st_size > 0:
            with Image.open(dst_path) as im:
                im.verify()
            with Image.open(dst_path) as im:
                im.load()
                w, h = im.size
        else:
            raw = xp3z.read_entry(vol1_path, entry)
            with Image.open(io.BytesIO(raw)) as im:
                if stem.startswith("sd"):
                    bg_stem = sd_bg_map.get(stem) or sd_bg_map.get(_cg_group_id(stem), "")
                    bg_raw = None
                    if bg_stem:
                        bg_entry = bg_entries.get(f"{bg_stem}.png") or bg_entries.get(f"{bg_stem}.jpg")
                        if bg_entry is not None:
                            bg_raw = xp3z.read_entry(bgimage_path, bg_entry)
                    rgb_im = _composite_sd(im, bg_raw)
                else:
                    rgb_im = im.convert("RGB") if im.mode != "RGB" else im.copy()

                if rgb_im.width > max_width:
                    new_h = max(1, round(rgb_im.height * (max_width / rgb_im.width)))
                    resample = getattr(Image, "Resampling", Image).LANCZOS
                    rgb_im = rgb_im.resize((max_width, new_h), resample)

                rgb_im.save(dst_path, format="JPEG", quality=quality, optimize=True)
                w, h = rgb_im.size

            # Verify written JPEG
            with Image.open(dst_path) as vim:
                vim.verify()
            with Image.open(dst_path) as vim:
                vim.load()
        extracted_count += 1

        gid = _cg_group_id(stem)
        groups.add(gid)
        assets.append({
            "asset_id": stem,
            "group_id": gid,
            "variant_idx": _variant_idx(stem),
            "rel_path": _to_rel_path(dst_path),
            "mime": "image/jpeg",
            "width": w,
            "height": h,
            "caption": _make_caption(stem, scene_titles),
            "is_cover": 0,
        })

    manifest = {
        "book_id": BOOK_ID,
        "candidates_total": len(targets),
        "extracted_cgs": extracted_count,
        "groups": len(groups),
        "has_cover": True,
        "cover": cover_entry["rel_path"],
        "assets": assets,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract ATRI Event CGs from vol1.xp3")
    parser.add_argument("--vol1", type=Path, default=DEFAULT_VOL1)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()

    manifest = extract_all(args.vol1, args.out_dir, overwrite=args.overwrite)
    print(
        f"Extracted {manifest['extracted_cgs']} CGs ({manifest['groups']} groups) "
        f"-> {args.out_dir / 'manifest.json'}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
