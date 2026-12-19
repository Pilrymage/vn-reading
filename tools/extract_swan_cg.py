#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Extract Event CGs (`ev_*`) from 092-Swan Song `cg.xp3` into `data/cg_assets/092-Swan Song/cg/`.

Reads `cgNames1` from `mode_cg.ks` (plus any `ev_*` referenced by `[bg file="ev_..."]`
in `patch3.xp3`), converts PNGs to RGB JPEG (max width 1280px, quality=85), preserves
`cover.jpg`, and writes `data/cg_assets/092-Swan Song/manifest.json`.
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

import build_swan_zh as S  # noqa: E402
import krkrxp3  # noqa: E402

BOOK_ID = "092-Swan Song"
DEFAULT_SWAN_DIR = Path(r"F:\Galgame\_extract_zh\092-Swan Song\SWANSONG")
DEFAULT_OUT_DIR = REPO_ROOT / "data" / "cg_assets" / BOOK_ID


def _to_rel_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _cg_group_id(stem: str) -> str:
    m = re.match(r"^(ev_\d+)", stem.lower())
    return m.group(1) if m else stem.lower()


def _parse_gallery_groups(patch2_path: Path) -> dict[str, tuple[str, int]]:
    """Return {ev_stem: (group_id, variant_idx)} from `mode_cg.ks` `cgNames1`."""
    mapping: dict[str, tuple[str, int]] = {}
    if not patch2_path.is_file():
        return mapping
    arc = krkrxp3.XP3(patch2_path, silent=True)
    txt = ""
    for f in arc:
        if "mode_cg" in f.file_path.lower():
            txt = S.EK.decode_script(f.read())
            break
    m = re.search(r"var\s+cgNames1\s*=\s*\[(.*?)\];", txt, re.S)
    if not m:
        return mapping
    for row_m in re.finditer(r"\[([^\[\]]+)\]", m.group(1)):
        items = re.findall(r"'([^']+)'", row_m.group(1))
        if len(items) >= 2:
            gid = items[0].lower()
            for idx, stem in enumerate(items[1:]):
                mapping[stem.lower()] = (gid, idx)
    return mapping


def _collect_scene_captions(ks_map: dict[str, str]) -> dict[str, str]:
    """Map `ev_*` stem -> Chinese/Japanese storyboard scene caption from `.ks` files."""
    captions: dict[str, str] = {}
    for name in sorted(ks_map):
        if name.lower() in ("scr.ks", "_first.ks"):
            continue
        lines = ks_map[name].splitlines()
        cur_note = ""
        for line in lines:
            st = line.strip().lstrip("\x7f")
            if st.startswith(";//"):
                body = st[3:].strip()
                if body.startswith("CONTE"):
                    body = re.sub(r"^CONTE\d*\s*", "", body).strip()
                elif body.startswith("イメージ・"):
                    body = body[len("イメージ・"):].strip()
                elif body.startswith("背景"):
                    body = body[2:].strip(" 　・")
                if body and not body.startswith(("【", "竹", "上", "TEXT")):
                    cur_note = body
            m = re.search(r'\[bg\b[^\]]*file\s*=\s*"?([^\s"\]]+)', st, re.I)
            if m:
                fn = m.group(1).lower()
                if fn.startswith("ev_") and fn not in captions and cur_note:
                    captions[fn] = cur_note
    return captions


def extract_all(
    swan_dir: Path = DEFAULT_SWAN_DIR,
    out_dir: Path = DEFAULT_OUT_DIR,
    max_width: int = 1280,
    quality: int = 85,
    overwrite: bool = False,
) -> dict[str, Any]:
    cg_xp3 = swan_dir / "cg.xp3"
    patch2_xp3 = swan_dir / "patch2.xp3"
    patch3_xp3 = swan_dir / "patch3.xp3"
    if not cg_xp3.is_file():
        raise FileNotFoundError(f"cg.xp3 not found: {cg_xp3}")

    gallery_map = _parse_gallery_groups(patch2_xp3)
    ks_map = S.read_xp3_ks(patch3_xp3) if patch3_xp3.is_file() else {}
    captions = _collect_scene_captions(ks_map)

    referenced_evs: set[str] = set()
    for name, txt in ks_map.items():
        if name.lower() in ("scr.ks", "_first.ks"):
            continue
        for m in re.finditer(r'\[bg\b[^\]]*file\s*=\s*"?([^\s"\]]+)', txt, re.I):
            fn = m.group(1).lower()
            if fn.startswith("ev_"):
                referenced_evs.add(fn)

    wanted = set(gallery_map.keys()) | referenced_evs
    arc_cg = krkrxp3.XP3(cg_xp3, silent=True)
    cg_entries: dict[str, Any] = {}
    for entry in arc_cg:
        fp = entry.file_path.lower()
        if fp.endswith(".png") and fp.startswith("ev_"):
            stem = fp[:-4]
            if not wanted or stem in wanted:
                cg_entries[stem] = entry

    cg_dir = out_dir / "cg"
    cg_dir.mkdir(parents=True, exist_ok=True)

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
        cw, ch = (389, 560)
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
    extracted = 0

    for stem in sorted(cg_entries):
        dst_path = cg_dir / f"{stem}.jpg"
        if not overwrite and dst_path.is_file() and dst_path.stat().st_size > 0:
            with Image.open(dst_path) as im:
                im.verify()
            with Image.open(dst_path) as im:
                im.load()
                w, h = im.size
        else:
            raw = cg_entries[stem].read()
            with Image.open(io.BytesIO(raw)) as im:
                rgb_im = im.convert("RGB") if im.mode != "RGB" else im.copy()
                if rgb_im.width > max_width:
                    new_h = max(1, round(rgb_im.height * (max_width / rgb_im.width)))
                    resample = getattr(Image, "Resampling", Image).LANCZOS
                    rgb_im = rgb_im.resize((max_width, new_h), resample)
                rgb_im.save(dst_path, format="JPEG", quality=quality, optimize=True)
                w, h = rgb_im.size
            with Image.open(dst_path) as vim:
                vim.verify()
            with Image.open(dst_path) as vim:
                vim.load()
        extracted += 1

        gid, vidx = gallery_map.get(stem, (_cg_group_id(stem), 0))
        groups.add(gid)
        cap_note = captions.get(stem, "")
        caption = f"Swan Song · {cap_note}（{stem}）" if cap_note else f"Swan Song · 事件插画 {stem}"
        assets.append({
            "asset_id": stem,
            "group_id": gid,
            "variant_idx": vidx,
            "rel_path": _to_rel_path(dst_path),
            "mime": "image/jpeg",
            "width": w,
            "height": h,
            "caption": caption,
            "is_cover": 0,
        })

    manifest = {
        "book_id": BOOK_ID,
        "candidates_total": len(cg_entries),
        "extracted_cgs": extracted,
        "groups": len(groups),
        "has_cover": True,
        "cover": cover_entry["rel_path"],
        "assets": assets,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract Swan Song Event CGs from cg.xp3")
    parser.add_argument("--swan-dir", type=Path, default=DEFAULT_SWAN_DIR)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()

    manifest = extract_all(args.swan_dir, args.out_dir, overwrite=args.overwrite)
    print(
        f"Extracted {manifest['extracted_cgs']} CGs ({manifest['groups']} groups) "
        f"-> {args.out_dir / 'manifest.json'}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
