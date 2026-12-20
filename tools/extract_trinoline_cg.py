#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Extract Event CGs (`ev*` / `evh*`) for 088-Trinoline from `bg.paz`.

Scans `cnscr.paz` for `.stage * <ev*.png>` references, selects one canonical
representative image per CG subgroup (`evh?\d+_\d+[a-z]?`), converts to RGB JPEG
(max width 1280px, quality=85) under `data/cg_assets/088-Trinoline/cg/`,
preserves `cover.jpg`, and writes `data/cg_assets/088-Trinoline/manifest.json`.
"""
from __future__ import annotations

import argparse
import io
import json
import re
import sys
from pathlib import Path
from typing import Any

from Crypto.Cipher import Blowfish as _CBlowfish
from PIL import Image

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import engine_paz as _EP  # noqa: E402
from engine_paz import PazArchive, load_keys  # noqa: E402


def _swap4(b: bytes) -> bytes:
    ba = bytearray(b)
    ba[0::4], ba[1::4], ba[2::4], ba[3::4] = b[3::4], b[2::4], b[1::4], b[0::4]
    return bytes(ba)


class _FastBlowfish:
    def __init__(self, key: bytes):
        self._c = _CBlowfish.new(key, _CBlowfish.MODE_ECB)

    def decrypt(self, data: bytes) -> bytes:
        n = len(data) - (len(data) % 8)
        if n == 0:
            return data
        out = _swap4(self._c.decrypt(_swap4(data[:n])))
        return out + data[n:] if n < len(data) else out


_EP.Blowfish = _FastBlowfish

BOOK_ID = "088-Trinoline"
DEFAULT_ZH_DIR = Path(r"F:\Galgame\_extract_zh\088-Trinoline\Trinoline v2.0")
DEFAULT_OUT_DIR = REPO_ROOT / "data" / "cg_assets" / BOOK_ID

_TAG_PREFIX_RE = re.compile(r"^\[[^\]]+\]")
_SUBGROUP_RE = re.compile(r"^(evh?\d+_\d+[a-z]?)")
_BASE_GROUP_RE = re.compile(r"^(evh?\d+_\d+)")


def _to_rel_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def subgroup_id(filename: str) -> str:
    stem = Path(filename.lower()).stem
    m = _SUBGROUP_RE.match(stem)
    return m.group(1) if m else stem


def base_group_id(filename: str) -> str:
    stem = Path(filename.lower()).stem
    m = _BASE_GROUP_RE.match(stem)
    return m.group(1) if m else stem


def _variant_rank(filename: str) -> tuple[int, int, str]:
    fn = filename.lower()
    penalty = 0
    if "_kaisou" in fn:
        penalty += 10
    if "_mugai" in fn:
        penalty += 5
    if "_big" in fn:
        penalty += 3
    return (penalty, len(fn), fn)


def extract_all(
    zh_dir: Path = DEFAULT_ZH_DIR,
    out_dir: Path = DEFAULT_OUT_DIR,
    max_width: int = 1280,
    quality: int = 85,
    overwrite: bool = False,
) -> dict[str, Any]:
    keys = load_keys()["Trinoline (jp)"]
    scr_arc = PazArchive(zh_dir / "cnscr.paz", keys["scr"])
    bg_arc = PazArchive(zh_dir / "bg.paz", keys["bg"])

    bg_lookup: dict[str, Any] = {
        ent.name.lower(): ent
        for ent in bg_arc.entries
        if ent.name.lower().endswith(".png")
    }

    subgroup_candidates: dict[str, list[str]] = {}
    for ent in sorted(scr_arc.entries, key=lambda e: e.name):
        lo = ent.name.lower()
        if not lo.endswith(".sc") or lo.startswith("mem") or lo in ("test.sc", "movie.sc"):
            continue
        txt = scr_arc.read(ent).decode("gbk", "replace")
        for ln in txt.splitlines():
            st = ln.strip()
            if not st.startswith(".stage"):
                continue
            parts = st.split()
            if len(parts) < 3:
                continue
            fn = _TAG_PREFIX_RE.sub("", parts[2]).lower()
            if fn.startswith("ev") and fn in bg_lookup:
                sg = subgroup_id(fn)
                subgroup_candidates.setdefault(sg, []).append(fn)

    chosen: dict[str, str] = {
        sg: min(set(cands), key=_variant_rank)
        for sg, cands in subgroup_candidates.items()
    }

    cg_dir = out_dir / "cg"
    cg_dir.mkdir(parents=True, exist_ok=True)

    manifest_path = out_dir / "manifest.json"
    cover_entry: dict[str, Any] | None = None
    if manifest_path.is_file():
        old = json.loads(manifest_path.read_text(encoding="utf-8"))
        for a in old.get("assets") or []:
            if a.get("is_cover") or a.get("asset_id") == "cover":
                cover_entry = dict(a)
                break

    if cover_entry is None:
        cover_path = out_dir / "cover.jpg"
        cw, ch = (400, 560)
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

    for sg in sorted(chosen):
        src_fn = chosen[sg]
        dst_path = cg_dir / f"{sg}.jpg"
        if not overwrite and dst_path.is_file() and dst_path.stat().st_size > 0:
            with Image.open(dst_path) as im:
                im.load()
                w, h = im.size
        else:
            raw = bg_arc.read(bg_lookup[src_fn])
            with Image.open(io.BytesIO(raw)) as im:
                rgb_im = im.convert("RGB") if im.mode != "RGB" else im.copy()
                if rgb_im.width > max_width:
                    new_h = max(1, round(rgb_im.height * (max_width / rgb_im.width)))
                    resample = getattr(Image, "Resampling", Image).LANCZOS
                    rgb_im = rgb_im.resize((max_width, new_h), resample)
                rgb_im.save(dst_path, format="JPEG", quality=quality, optimize=True)
                w, h = rgb_im.size
        extracted += 1
        bgid = base_group_id(src_fn)
        groups.add(bgid)
        assets.append({
            "asset_id": sg,
            "group_id": bgid,
            "variant_idx": 0,
            "rel_path": _to_rel_path(dst_path),
            "mime": "image/jpeg",
            "width": w,
            "height": h,
            "caption": f"Trinoline · 事件插画 {sg}",
            "is_cover": 0,
        })

    manifest = {
        "book_id": BOOK_ID,
        "source": str(zh_dir),
        "cover": cover_entry["rel_path"],
        "cg_count": extracted,
        "group_count": len(groups),
        "assets": assets,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "book_id": BOOK_ID,
        "extracted": extracted,
        "groups": len(groups),
        "manifest": str(manifest_path),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Extract 088-Trinoline Event CGs")
    parser.add_argument("--zh-dir", type=Path, default=DEFAULT_ZH_DIR)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args(argv)
    res = extract_all(args.zh_dir, args.out_dir, overwrite=args.overwrite)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
