#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract real Event CGs from 038-Adabana Odd Tales's `layer.arc` (AKB) into
`data/cg_assets/038-Adabana Odd Tales/` and update `manifest.json`.
"""
from __future__ import annotations

import json
import re
import struct
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any

from PIL import Image, ImageStat

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
DATA_DIR = REPO_ROOT / "data"
BOOK_ID = "038-Adabana Odd Tales"
OUT_DIR = DATA_DIR / "cg_assets" / BOOK_ID
GAME_DIR = Path(r"F:\Galgame\_extract\038-Adabana Odd Tales\Adabana Odd Tales")
LAYER_ARC = GAME_DIR / "layer.arc"
SCRIPT_ARC = GAME_DIR / "script.arc"
GARBRO_APP = Path(r"F:\Galgame\_tools\garbro\app")

if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
import engine_liarsoft_gsi as gsi  # noqa: E402

MAX_WIDTH = 1280
JPEG_QUALITY = 82
MIN_W = 400
MIN_H = 300


def _dec_name(raw_bytes: bytes) -> str:
    nl = len(raw_bytes)
    return bytes((b + (nl - i)) & 0xFF for i, b in enumerate(raw_bytes)).decode("cp932", "replace")


def _read_gsi_index(path: Path) -> list[tuple[str, int, int, int]]:
    with path.open("rb") as f:
        ib = int.from_bytes(f.read(4), "little")
        idx = f.read(ib)
    pos = 0
    out: list[tuple[str, int, int, int]] = []
    while pos < len(idx):
        nl = idx[pos]
        name = _dec_name(idx[pos + 1 : pos + 1 + nl])
        sz, dsz, off = struct.unpack_from(">III", idx, pos + 1 + nl)
        out.append((name, sz, dsz, off))
        pos += 13 + nl
    return out


def _referenced_evs() -> set[str]:
    entries, blob = gsi.read_arc(SCRIPT_ARC)
    refs: set[str] = set()
    for raw_name, sz, dsz, off in entries:
        dn = _dec_name(raw_name.encode("latin-1"))
        if not dn.startswith("S"):
            continue
        data = gsi.lzss_decompress(blob[off : off + sz], capacity=dsz)
        for _addr, _op, k, v in gsi.mes_tokens(data)[3]:
            if k in ("STR", "PUSHSTR") and v.lower().endswith(b".akb"):
                s = v.decode("cp932", "replace").upper()
                if s.startswith("EV"):
                    refs.add(s)
    return refs


def _cg_group_id(stem: str) -> str:
    s = stem.lower()
    m = re.match(r"^(ev\d+_\d+)", s)
    if m:
        return m.group(1)
    m2 = re.match(r"^(ev\d+)", s)
    if m2:
        return m2.group(1)
    return s


def _decode_akb_batch(akb_files: list[Path], png_dir: Path) -> None:
    png_dir.mkdir(parents=True, exist_ok=True)
    ps_script = png_dir / "_decode_akb.ps1"
    ps_script.write_text(
        f'''
Add-Type -Path "{GARBRO_APP / "GameRes.dll"}"
Add-Type -Path "{GARBRO_APP / "ArcFormats.dll"}"
Add-Type -AssemblyName PresentationCore
$fmt = [GameRes.Formats.Silky.AkbFormat]::new()
Get-ChildItem -Path "{akb_files[0].parent}" -Filter "*.akb" | ForEach-Object {{
    $dst = Join-Path "{png_dir}" ($_.BaseName + ".png")
    if (Test-Path $dst) {{ return }}
    $s = [GameRes.BinaryStream]::FromFile($_.FullName)
    try {{
        $meta = $fmt.ReadMetaData($s)
        if ($null -eq $meta) {{ return }}
        $s.Position = 0
        $img = $fmt.Read($s, $meta)
        $enc = [System.Windows.Media.Imaging.PngBitmapEncoder]::new()
        $enc.Frames.Add([System.Windows.Media.Imaging.BitmapFrame]::Create($img.Bitmap))
        $fs = [IO.File]::OpenWrite($dst)
        try {{ $enc.Save($fs) }} finally {{ $fs.Dispose() }}
    }} finally {{
        $s.Dispose()
    }}
}}
''',
        encoding="utf-8",
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps_script)],
        check=True,
    )


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    refs = _referenced_evs()
    entries = _read_gsi_index(LAYER_ARC)
    ev_entries = [
        (nm, sz, dsz, off)
        for nm, sz, dsz, off in entries
        if nm.upper() in refs
    ]
    ev_entries.sort(key=lambda t: t[0].upper())

    # Cap at 220 balanced across groups
    by_grp: dict[str, list[tuple[str, int, int, int]]] = defaultdict(list)
    for item in ev_entries:
        gid = _cg_group_id(Path(item[0]).stem)
        by_grp[gid].append(item)
    selected: list[tuple[str, int, int, int]] = []
    max_d = max((len(v) for v in by_grp.values()), default=0)
    for d in range(max_d):
        for gid in sorted(by_grp):
            if d < len(by_grp[gid]):
                selected.append(by_grp[gid][d])
                if len(selected) >= 220:
                    break
        if len(selected) >= 220:
            break
    selected.sort(key=lambda t: t[0].upper())

    assets: list[dict[str, Any]] = []
    cover_path = OUT_DIR / "cover.jpg"
    if cover_path.is_file() and cover_path.stat().st_size > 0:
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

    # Check which JPEGs still need decoding
    need = []
    for nm, sz, dsz, off in selected:
        aid = Path(nm).stem.lower()
        dst = OUT_DIR / f"{aid}.jpg"
        if not (dst.is_file() and dst.stat().st_size > 0):
            need.append((nm, sz, dsz, off))

    if need:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            akb_dir = tmp_dir / "akb"
            png_dir = tmp_dir / "png"
            akb_dir.mkdir()
            akb_paths: list[Path] = []
            with LAYER_ARC.open("rb") as f:
                for nm, sz, _dsz, off in need:
                    f.seek(off)
                    p = akb_dir / Path(nm).name
                    p.write_bytes(f.read(sz))
                    akb_paths.append(p)
            _decode_akb_batch(akb_paths, png_dir)
            for nm, _sz, _dsz, _off in need:
                stem = Path(nm).stem
                png_p = png_dir / f"{stem}.png"
                if not png_p.is_file():
                    continue
                with Image.open(png_p) as im:
                    if im.width < MIN_W or im.height < MIN_H:
                        continue
                    rgb = im.convert("RGB")
                    if max(ImageStat.Stat(rgb.resize((64, 64))).stddev) < 4.0:
                        continue
                    if rgb.width > MAX_WIDTH:
                        nh = max(1, round(rgb.height * (MAX_WIDTH / rgb.width)))
                        rgb = rgb.resize((MAX_WIDTH, nh), getattr(Image, "Resampling", Image).LANCZOS)
                    rgb.save(OUT_DIR / f"{stem.lower()}.jpg", format="JPEG", quality=JPEG_QUALITY, optimize=True)

    group_counts: dict[str, int] = defaultdict(int)
    extracted = 0
    for nm, _sz, _dsz, _off in selected:
        aid = Path(nm).stem.lower()
        dst = OUT_DIR / f"{aid}.jpg"
        if not dst.is_file():
            continue
        with Image.open(dst) as ex:
            w, h = ex.size
        gid = _cg_group_id(aid)
        v_idx = group_counts[gid]
        group_counts[gid] += 1
        assets.append({
            "asset_id": aid,
            "group_id": gid,
            "variant_idx": v_idx,
            "rel_path": f"data/cg_assets/{BOOK_ID}/{aid}.jpg",
            "mime": "image/jpeg",
            "width": w,
            "height": h,
            "caption": f"事件插画 {aid.upper()}",
            "is_cover": 0,
        })
        extracted += 1

    summary = {
        "book_id": BOOK_ID,
        "candidates_total": len(ev_entries),
        "extracted_cgs": extracted,
        "groups": len(group_counts),
        "has_cover": any(a["is_cover"] == 1 for a in assets),
        "cover": f"data/cg_assets/{BOOK_ID}/cover.jpg",
        "deferred_reason": "",
        "assets": assets,
    }
    (OUT_DIR / "manifest.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[{BOOK_ID}] extracted={extracted}/{len(ev_entries)} groups={len(group_counts)} cover={summary['has_cover']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
