#!/usr/bin/env python3
"""Extract Event CGs (EV_*.PNG) from 036-Robotics;Notes bg.cpk into data/cg_assets/036-Robotics;Notes/."""

from __future__ import annotations

import io
import json
import re
import struct
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from engine_cpk import UtfTable, crilayla_decompress  # noqa: E402

BOOK_ID = "036-Robotics;Notes"
GAME_BG_CPK = Path(r"F:\Galgame\_extract\036-Robotics;Notes\ROBOTICS;NOTES ELITE\bg.cpk")
OUT_DIR = ROOT / "data" / "cg_assets" / BOOK_ID
CG_DIR = OUT_DIR / "cg"
MANIFEST_PATH = OUT_DIR / "manifest.json"
MAX_DIM = 1024

PREFIX_CAPTION = {
    "EV_AIR": "爱理 Event CG",
    "EV_AKI": "秋穗 Event CG",
    "EV_FRA": "芙劳 Event CG",
    "EV_GUN": "GUNVARREL / 机器人 Event CG",
    "EV_IRE": "伊礼瑞榎 Event CG",
    "EV_JUN": "淳和 Event CG",
    "EV_KAI": "海翔 Event CG",
    "EV_MIS": "美纱希 Event CG",
    "EV_NAE": "绹 Event CG",
    "EV_ROB": "机器人 Event CG",
    "EV_SUB": "昴 Event CG",
    "EV_ZZZ": "结局 / 关键 Event CG",
}


def read_cpk_toc(fp) -> tuple[int, list[dict]]:
    fp.seek(0)
    hdr = fp.read(0x800)
    _, _, tbl_sz = struct.unpack_from("<4sIQ", hdr, 0)
    cpk_tbl = UtfTable(hdr[0x10 : 0x10 + tbl_sz]).rows[0]
    toc_off = cpk_tbl["TocOffset"]
    fp.seek(toc_off)
    _, _, tsz = struct.unpack_from("<4sIQ", fp.read(0x10), 0)
    rows = UtfTable(fp.read(tsz)).rows
    return toc_off, rows


def group_key(stem: str) -> str:
    m = re.match(r"^(EV_[A-Z0-9]+?\d+)", stem.upper())
    if m:
        return m.group(1)
    return stem.upper()


def caption_for(stem: str) -> str:
    up = stem.upper()
    for pref, desc in PREFIX_CAPTION.items():
        if up.startswith(pref):
            return f"{desc} · {stem}"
    return f"Event CG · {stem}"


def main() -> None:
    CG_DIR.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    cover_assets = [a for a in manifest.get("assets", []) if a.get("is_cover")]

    ev_assets: list[dict] = []
    group_counts: dict[str, int] = {}

    with GAME_BG_CPK.open("rb") as fp:
        toc_off, rows = read_cpk_toc(fp)
        ev_rows = sorted(
            [r for r in rows if str(r.get("FileName", "")).upper().startswith("EV_")],
            key=lambda r: (r["FileName"], r["ID"]),
        )
        for r in ev_rows:
            fname = str(r["FileName"])
            stem = Path(fname).stem
            fp.seek(toc_off + r["FileOffset"])
            raw = fp.read(r["FileSize"])
            if raw[:8] == b"CRILAYLA":
                raw = crilayla_decompress(raw)
            img = Image.open(io.BytesIO(raw)).convert("RGB")
            w, h = img.size
            if max(w, h) > MAX_DIM:
                scale = MAX_DIM / max(w, h)
                img = img.resize((round(w * scale), round(h * scale)), Image.Resampling.LANCZOS)
                w, h = img.size
            out_jpg = CG_DIR / f"{stem}.jpg"
            img.save(out_jpg, format="JPEG", quality=88, optimize=True)

            grp = group_key(stem)
            vidx = group_counts.get(grp, 0)
            group_counts[grp] = vidx + 1
            ev_assets.append({
                "asset_id": stem,
                "group_id": grp,
                "variant_idx": vidx,
                "rel_path": f"data/cg_assets/{BOOK_ID}/cg/{stem}.jpg",
                "mime": "image/jpeg",
                "width": w,
                "height": h,
                "caption": caption_for(stem),
                "is_cover": 0,
            })

    manifest["candidates_total"] = len(ev_assets)
    manifest["extracted_cgs"] = len(ev_assets)
    manifest["groups"] = len(group_counts)
    manifest["deferred_reason"] = ""
    manifest["cgs"] = []
    manifest["assets"] = cover_assets + ev_assets
    MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Extracted {len(ev_assets)} Event CGs ({len(group_counts)} groups) -> {OUT_DIR}")


if __name__ == "__main__":
    main()
