#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Extract Event CGs (`ev_*`) for 068-11 Eyes from `patch.xp3` & `data.xp3`.

Uses `CxdecTjs` + `xp3filter.tjs` to decrypt the KiriKiri2 archives in a single
pass per archive, extracting all Event CG stems referenced at scene-group
appearances in the cached 11eyes scripts into `data/cg_assets/068-11 Eyes/cg/`,
converting PNGs to RGB JPEG (max width 1280px, quality=85) and updating
`manifest.json` while preserving `cover.jpg`.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from PIL import Image

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from engine_cxdec_tjs import CxdecTjs  # noqa: E402
from extract_kkz_probe import parse_files, read_entry_raw  # noqa: E402

BOOK_ID = "068-11 Eyes"
DEFAULT_GAME_DIR = Path(r"F:\Galgame\_extract\068-11 Eyes\11eyes")
DEFAULT_CACHE_DIR = Path(os.environ.get("TEMP", ".")) / "kkz_cache" / "11eyes"
DEFAULT_OUT_DIR = REPO_ROOT / "data" / "cg_assets" / BOOK_ID


def _to_rel_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _cg_group_id(stem: str) -> str:
    m = re.match(r"^(ev_[a-z]+\d+)", stem.lower())
    return m.group(1) if m else stem.lower()


def _variant_idx(stem: str) -> int:
    m = re.match(r"^ev_[a-z]+\d+([a-z]+)$", stem.lower())
    if not m:
        return 0
    return sum((ord(c) - ord("a")) for c in m.group(1))


def _collect_wanted_cgs(cache_dir: Path) -> tuple[set[str], dict[str, str]]:
    """Return (mounted_ev_stems, stem -> scene_title)."""
    wanted: set[str] = set()
    captions: dict[str, str] = {}
    for p in sorted(cache_dir.glob("*")):
        m = re.match(r"scenario__(.+)\.(txt|ks)$", p.name)
        if not m:
            continue
        stem = m.group(1)
        if stem.startswith(("test", "debug", "start", "badend", "cvtes", "full_cv")):
            continue
        txt = p.read_bytes().decode("utf-16-le", "replace").lstrip("\ufeff")
        scene_title = ""
        seen_groups: set[str] = set()
        for line in txt.splitlines():
            s = line.strip()
            if s.startswith("*start|") and not scene_title:
                scene_title = re.sub(r"\[[^\[\]]*\]", "", s.split("|", 1)[1]).strip()
            if s.startswith(";"):
                continue
            for mm in re.finditer(r"\[([^\[\]]+)\]", s):
                inner = mm.group(1).strip()
                if inner.startswith(("イベント表示", "event", "ev ", "ズーム出し")):
                    fm = re.search(r'(?:file\s*=\s*"?([^\s"]+)|\b(ev_[A-Za-z0-9_]+))', inner, re.I)
                    if fm:
                        fn = (fm.group(1) or fm.group(2)).lower()
                        if fn.endswith(".png"):
                            fn = fn[:-4]
                        if fn.startswith("ev_"):
                            gid = _cg_group_id(fn)
                            if gid not in seen_groups:
                                seen_groups.add(gid)
                                wanted.add(fn)
                                if fn not in captions and scene_title:
                                    captions[fn] = scene_title
    return wanted, captions


def extract_all(
    game_dir: Path = DEFAULT_GAME_DIR,
    cache_dir: Path = DEFAULT_CACHE_DIR,
    out_dir: Path = DEFAULT_OUT_DIR,
    max_width: int = 1280,
    quality: int = 85,
    overwrite: bool = False,
) -> dict[str, Any]:
    tjs_path = game_dir / "补丁" / "解密补丁" / "xp3filter.tjs"
    data_xp3 = game_dir / "data.xp3"
    patch_xp3 = game_dir / "patch.xp3"
    if not tjs_path.is_file():
        raise FileNotFoundError(f"xp3filter.tjs not found: {tjs_path}")

    wanted, captions = _collect_wanted_cgs(cache_dir)
    eng = CxdecTjs.from_tjs(tjs_path)

    # Index matching entries across data.xp3 and patch.xp3 (patch overrides data)
    sources: dict[str, tuple[Path, dict[str, Any]]] = {}
    if data_xp3.is_file():
        for entry in parse_files(data_xp3):
            nl = entry["name"].lower()
            if nl.startswith("evimage/") and nl.endswith(".png"):
                stem = Path(nl).stem.lower()
                if stem in wanted:
                    sources[stem] = (data_xp3, entry)
    if patch_xp3.is_file():
        for entry in parse_files(patch_xp3):
            nl = entry["name"].lower()
            if nl.endswith(".png"):
                stem = Path(nl).stem.lower()
                if stem in wanted:
                    sources[stem] = (patch_xp3, entry)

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
        cw, ch = (800, 1082)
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

    for stem in sorted(sources):
        dst_path = cg_dir / f"{stem}.jpg"
        if not overwrite and dst_path.is_file() and dst_path.stat().st_size > 0:
            with Image.open(dst_path) as im:
                im.verify()
            with Image.open(dst_path) as im:
                im.load()
                w, h = im.size
        else:
            arc_path, entry = sources[stem]
            pt = eng.decrypt(read_entry_raw(arc_path, entry), entry["adler"])
            with Image.open(io.BytesIO(pt)) as im:
                if im.mode == "RGBA":
                    bg = Image.new("RGBA", im.size, (16, 16, 20, 255))
                    bg.alpha_composite(im)
                    rgb_im = bg.convert("RGB")
                else:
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

        gid = _cg_group_id(stem)
        groups.add(gid)
        scene_title = captions.get(stem, "")
        caption = f"11eyes · {scene_title}（{stem}）" if scene_title else f"11eyes · 事件插画 {stem}"
        assets.append({
            "asset_id": stem,
            "group_id": gid,
            "variant_idx": _variant_idx(stem),
            "rel_path": _to_rel_path(dst_path),
            "mime": "image/jpeg",
            "width": w,
            "height": h,
            "caption": caption,
            "is_cover": 0,
        })

    manifest = {
        "book_id": BOOK_ID,
        "candidates_total": len(wanted),
        "extracted_cgs": extracted,
        "groups": len(groups),
        "has_cover": True,
        "cover": cover_entry["rel_path"],
        "assets": assets,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract 11eyes Event CGs from data.xp3 & patch.xp3")
    parser.add_argument("--game-dir", type=Path, default=DEFAULT_GAME_DIR)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()

    manifest = extract_all(args.game_dir, args.cache_dir, args.out_dir, overwrite=args.overwrite)
    print(
        f"Extracted {manifest['extracted_cgs']} CGs ({manifest['groups']} groups) "
        f"-> {args.out_dir / 'manifest.json'}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
