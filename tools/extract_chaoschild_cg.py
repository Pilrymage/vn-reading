#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract all 212 Chaos;Child Event CGs (`EV_*.png`) from `bg2.mpk` + `bg2.mpkup`.

Reads MAGES. MPK v2 archive `USRDIR/bg2.mpk` (applying patched overrides from
`patch_cc/bg2.mpkup`, e.g. `EV_ZZZ007B.png`), converts every `EV_*.png` to a
clean RGB JPEG (max dimension 1024px) in `data/cg_assets/022-Chaos;Child/cg/`,
and updates `data/cg_assets/022-Chaos;Child/manifest.json` while preserving the
existing cover entry.
"""
from __future__ import annotations

import argparse
import io
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

from PIL import Image

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from engine_mpk import read_mpk  # noqa: E402
from extract_sc3_cc import iter_mpkup  # noqa: E402

GAME_DIR = Path(r"F:\Galgame\_extract\022-Chaos;Child")
OUT_DIR = REPO_ROOT / "data" / "cg_assets" / "022-Chaos;Child"
BOOK_ID = "022-Chaos;Child"
MAX_DIM = 1024

PREFIX_LABELS: dict[str, str] = {
    "EV_CNG": "共通/异变",
    "EV_HAN": "香月华",
    "EV_HIN": "有村雏绘",
    "EV_KUN": "久野里澪",
    "EV_NGN": "宫代拓留",
    "EV_NON": "来栖乃乃",
    "EV_SEN": "泉理",
    "EV_SER": "尾上世莉架",
    "EV_UKI": "山添羽希",
    "EV_ZZZ": "事件场景",
}


def _group_id(stem: str) -> str:
    m = re.match(r"^(EV_[A-Z]+\d+)", stem)
    return m.group(1) if m else stem


def _caption(stem: str) -> str:
    label = PREFIX_LABELS.get(stem[:6], "Event CG")
    return f"{label} Event CG · {stem}"


def _to_rgb_jpeg(raw: bytes, out_path: Path, max_dim: int = MAX_DIM) -> tuple[int, int]:
    with Image.open(io.BytesIO(raw)) as im:
        if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
            bg = Image.new("RGB", im.size, (0, 0, 0))
            rgba = im.convert("RGBA")
            bg.paste(rgba, mask=rgba.split()[3])
            rgb = bg
        else:
            rgb = im.convert("RGB")
        w, h = rgb.size
        if max(w, h) > max_dim:
            scale = max_dim / float(max(w, h))
            nw, nh = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
            rgb = rgb.resize((nw, nh), Image.Resampling.LANCZOS)
            w, h = rgb.size
        out_path.parent.mkdir(parents=True, exist_ok=True)
        rgb.save(out_path, format="JPEG", quality=88, optimize=True)
        return w, h


def extract_cgs(game_dir: Path = GAME_DIR, out_dir: Path = OUT_DIR) -> dict[str, Any]:
    bg2_mpk = game_dir / "USRDIR" / "bg2.mpk"
    bg2_up = game_dir / "patch_cc" / "bg2.mpkup"
    if not bg2_mpk.is_file():
        raise FileNotFoundError(f"Missing {bg2_mpk}")

    patches: dict[str, bytes] = {}
    if bg2_up.is_file():
        for name, data in iter_mpkup(bg2_up):
            if name.upper().startswith("EV_"):
                patches[name] = data

    entries = [(n, o, s) for n, o, s in read_mpk(bg2_mpk) if n.upper().startswith("EV_")]
    cg_dir = out_dir / "cg"
    cg_dir.mkdir(parents=True, exist_ok=True)

    manifest_path = out_dir / "manifest.json"
    old_manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
    cover_assets = [a for a in (old_manifest.get("assets") or []) if a.get("is_cover")]
    if not cover_assets and (out_dir / "cover.jpg").is_file():
        with Image.open(out_dir / "cover.jpg") as cim:
            cw, ch = cim.size
        cover_assets = [{
            "asset_id": "cover",
            "group_id": "cover",
            "variant_idx": 0,
            "rel_path": f"data/cg_assets/{BOOK_ID}/cover.jpg",
            "mime": "image/jpeg",
            "width": cw,
            "height": ch,
            "caption": f"{BOOK_ID} 封面",
            "is_cover": 1,
        }]

    group_counts: dict[str, int] = defaultdict(int)
    cg_assets: list[dict[str, Any]] = []
    with bg2_mpk.open("rb") as fh:
        for name, off, sz in entries:
            stem = Path(name).stem.upper()
            if name in patches:
                raw = patches[name]
            else:
                fh.seek(off)
                raw = fh.read(sz)
            out_jpg = cg_dir / f"{stem}.jpg"
            w, h = _to_rgb_jpeg(raw, out_jpg)
            gid = _group_id(stem)
            vidx = group_counts[gid]
            group_counts[gid] += 1
            cg_assets.append({
                "asset_id": stem,
                "group_id": gid,
                "variant_idx": vidx,
                "rel_path": f"data/cg_assets/{BOOK_ID}/cg/{stem}.jpg",
                "mime": "image/jpeg",
                "width": w,
                "height": h,
                "caption": _caption(stem),
                "is_cover": 0,
            })

    manifest = {
        "book_id": BOOK_ID,
        "candidates_total": len(cg_assets),
        "extracted_cgs": len(cg_assets),
        "groups": len(group_counts),
        "has_cover": bool(cover_assets),
        "cover": cover_assets[0]["rel_path"] if cover_assets else "",
        "deferred_reason": "",
        "cgs": [],
        "assets": cover_assets + cg_assets,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--game-dir", type=Path, default=GAME_DIR)
    ap.add_argument("--out-dir", type=Path, default=OUT_DIR)
    args = ap.parse_args()
    m = extract_cgs(args.game_dir, args.out_dir)
    print(f"Extracted {m['extracted_cgs']} Event CGs ({m['groups']} groups) -> {args.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
