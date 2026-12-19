#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Extract & composite Event CGs (`ev*`) from 103-Newton `image.int` + `update10.int`.

Preserves existing `cover.jpg` and the 35 existing `plugin/` CG assets in
`data/cg_assets/103-Newton And the Apple Tree/manifest.json`, and appends
composited `ev*` Event CGs (`cg/<asset_id>.jpg`) referenced by `scene.int`.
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

import cs2_common as C  # noqa: E402

BOOK_ID = "103-Newton And the Apple Tree"
DEFAULT_GAME_DIR = Path(r"F:\Galgame\_extract\103-Newton And the Apple Tree\Newton and the Apple Tree")
DEFAULT_OUT_DIR = REPO_ROOT / "data" / "cg_assets" / BOOK_ID
MAX_NEW_CGS = 180


def _cg_group_id(stem: str) -> str:
    m = re.match(r"^(ev[a-z]+\d+)", stem.lower())
    return m.group(1) if m else stem.lower()


def resolve_ev_spec(ev_arg: str, available: set[str]) -> tuple[str, list[str]]:
    """Resolve `evb03,b,0,c,a,s,a` or `eva01a` -> (canonical_id, [layer_stems])."""
    arg = ev_arg.strip().lower()
    if "," not in arg:
        if arg in available:
            return arg, [arg]
        return "", []
    parts = arg.split(",")
    base = parts[0]
    p1 = parts[1] if len(parts) > 1 else ""
    base_stem = ""
    if p1 and p1 != "0":
        for cand in (base + p1, f"{base}_{p1}"):
            if cand in available:
                base_stem = cand
                break
    if not base_stem and base in available:
        base_stem = base
    if not base_stem:
        return "", []

    layers = [base_stem]
    for ch in parts[2:]:
        if not ch or ch == "0":
            continue
        found = ""
        for z in range(1, 7):
            cand = f"{base}_{'0' * z}{ch}"
            if cand in available:
                found = cand
                break
        if not found and f"{base}_{ch}" in available:
            found = f"{base}_{ch}"
        if found:
            layers.append(found)
    return base_stem, layers


def _collect_ev_specs(scene_path: Path) -> list[str]:
    _enc, fk, ents = C.read_kif_index(scene_path)
    specs: list[str] = []
    seen: set[str] = set()
    with scene_path.open("rb") as fh:
        for e in ents[1:]:
            if not e["ok"]:
                continue
            fh.seek(e["off"])
            blob = C.fast_bf_decrypt(fh.read(e["len"]), fk)
            if not blob.startswith(b"CatScene"):
                continue
            body = C.split_cst(blob)
            if not body:
                continue
            for t, c in C.scan_cst_records(body):
                if t != C.T_CMD:
                    continue
                s = c.decode("cp932", "ignore").strip()
                toks = s.split()
                if len(toks) >= 3 and toks[0].lower() in ("eg", "bg"):
                    arg = toks[2].lower()
                    if arg.startswith("ev") and arg not in seen:
                        seen.add(arg)
                        specs.append(arg)
    return specs


def extract_all(
    game_dir: Path = DEFAULT_GAME_DIR,
    out_dir: Path = DEFAULT_OUT_DIR,
    max_width: int = 1280,
    quality: int = 85,
    overwrite: bool = False,
) -> dict[str, Any]:
    scene_path = game_dir / "scene.int"
    image_path = game_dir / "image.int"
    update_path = game_dir / "update10.int"

    _enc, fk_img, ents_img = C.read_kif_index(image_path)
    img_map: dict[str, dict[str, Any]] = {}
    for e in ents_img[1:]:
        if not e["ok"]:
            continue
        nm = C.decode_kif_name_by_ext(e["name_raw"], "hg3").lower()
        if nm.endswith(".hg3"):
            stem = nm[:-4]
            if stem.startswith("ev"):
                img_map[stem] = e

    upd_map: dict[str, dict[str, Any]] = {}
    upd_raw = b""
    if update_path.is_file():
        _e2, _f2, ents_u = C.read_kif_index(update_path)
        upd_raw = update_path.read_bytes()
        for e in ents_u:
            nm = e["name_raw"].decode("cp932", "replace").lower()
            if nm.endswith(".hg3"):
                stem = nm[:-4]
                if stem.startswith("ev"):
                    upd_map[stem] = e

    available = set(img_map) | set(upd_map)
    specs = _collect_ev_specs(scene_path)

    # Pick one representative composite layer list per canonical `base_stem`
    targets: dict[str, list[str]] = {}
    for sp in specs:
        cid, layers = resolve_ev_spec(sp, available)
        if cid and cid not in targets:
            targets[cid] = layers
        if len(targets) >= MAX_NEW_CGS:
            break

    # Load existing manifest to preserve cover + existing 35 plugin assets
    manifest_path = out_dir / "manifest.json"
    existing_assets: list[dict[str, Any]] = []
    if manifest_path.is_file():
        old_m = json.loads(manifest_path.read_text(encoding="utf-8"))
        for a in old_m.get("assets") or []:
            if not str(a.get("rel_path") or "").endswith(f"/{a.get('asset_id')}.jpg") or "/cg/" not in str(a.get("rel_path") or ""):
                existing_assets.append(dict(a))
    if not existing_assets:
        existing_assets.append(C.load_cover_asset(out_dir, BOOK_ID, REPO_ROOT))

    seen_ids = {a["asset_id"] for a in existing_assets}
    cg_dir = out_dir / "cg"
    cg_dir.mkdir(parents=True, exist_ok=True)
    group_counts: dict[str, int] = {}

    with image_path.open("rb") as fh_img:
        def load_hg3_layer(stem: str) -> tuple[Image.Image, dict[str, int]]:
            if stem in upd_map:
                e = upd_map[stem]
                raw_hg3 = upd_raw[e["off"] : e["off"] + e["len"]]
            else:
                e = img_map[stem]
                fh_img.seek(e["off"])
                raw_hg3 = C.fast_bf_decrypt(fh_img.read(e["len"]), fk_img)
            return C.decode_hg3(raw_hg3)

        for cid in sorted(targets):
            if cid in seen_ids:
                continue
            dst = cg_dir / f"{cid}.jpg"
            if not overwrite and dst.is_file() and dst.stat().st_size > 0:
                with Image.open(dst) as im:
                    w, h = im.size
            else:
                layers = targets[cid]
                base_im, base_meta = load_hg3_layer(layers[0])
                cw, ch = base_meta["tw"], base_meta["th"]
                canvas = Image.new("RGBA", (cw, ch), (16, 16, 16, 255))
                canvas.paste(base_im, (base_meta["x"], base_meta["y"]), base_im)
                for lstem in layers[1:]:
                    try:
                        lim, lmeta = load_hg3_layer(lstem)
                        canvas.paste(lim, (lmeta["x"], lmeta["y"]), lim)
                    except Exception:
                        continue
                if canvas.width < 400 or canvas.height < 300:
                    continue
                w, h = C.save_rgb_jpeg(canvas, dst, max_width=max_width, quality=quality)

            gid = _cg_group_id(cid)
            vidx = group_counts.get(gid, 0)
            group_counts[gid] = vidx + 1
            rel_path = dst.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
            existing_assets.append({
                "asset_id": cid,
                "group_id": gid,
                "variant_idx": vidx,
                "rel_path": rel_path,
                "mime": "image/jpeg",
                "width": w,
                "height": h,
                "caption": f"牛顿与苹果树 · 事件插画 {cid}",
                "is_cover": 0,
            })
            seen_ids.add(cid)

    cover_entry = next((a for a in existing_assets if a.get("is_cover")), existing_assets[0])
    manifest = {
        "book_id": BOOK_ID,
        "candidates_total": len(existing_assets) - 1,
        "extracted_cgs": len(existing_assets) - 1,
        "groups": len({a.get("group_id") for a in existing_assets if not a.get("is_cover")}),
        "has_cover": True,
        "cover": cover_entry["rel_path"],
        "deferred_reason": "",
        "assets": existing_assets,
    }
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Newton manifest updated: total_cgs={manifest['extracted_cgs']} ({manifest['groups']} groups) -> {out_dir}")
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
