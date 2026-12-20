#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""Extract Event CGs (`ev*`) for 069-9 Nine (はるいろはるこいはるのかぜ) from `evimage.xp3`.

Uses GARbro's `CxEncryption` ("9 -Nine- Kokonotsu Kokonoka Kokonoiro") via
Windows PowerShell (.NET Framework) to batch-decrypt the CXDEC PNGs in
`evimage.xp3`, converts them to RGB JPEG (max width 1280px, quality=85) under
`data/cg_assets/069-9 Nine/cg/`, and writes `manifest.json` preserving `cover.jpg`.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import engine_kirikiri_xp3z as xp3z  # noqa: E402
from engine_cxdec_psb import Psb  # noqa: E402

BOOK_ID = "069-9 Nine"
DEFAULT_GAME_DIR = Path(r"F:\Galgame\_extract\069-9 Nine\9-nine-はるいろはるこいはるのかぜ")
DEFAULT_GARBRO_DIR = Path(r"F:\Galgame\_tools\garbro\app")
DEFAULT_PSB_DIR = Path(os.environ.get("TEMP", ".")) / "kkz_cache" / "nine_psb"
DEFAULT_OUT_DIR = REPO_ROOT / "data" / "cg_assets" / BOOK_ID


def _to_rel_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _cg_group_id(stem: str) -> str:
    m = re.match(r"^(ev\d+)", stem.lower())
    return m.group(1) if m else stem.lower()


def _variant_idx(stem: str) -> int:
    m = re.match(r"^ev\d+([a-z]+)", stem.lower())
    if not m:
        return 0
    return sum((ord(c) - ord("a")) for c in m.group(1))


def _collect_referenced_evs(psb_dir: Path) -> set[str]:
    refs: set[str] = set()
    if not psb_dir.is_dir():
        return refs
    for p in sorted(psb_dir.glob("scn__c*.scn")):
        psb = Psb(p.read_bytes())
        root = psb.parse(psb.entrypoint)[0]
        for sc in root.get("scenes") or []:
            for t in sc.get("texts") or []:
                if len(t) >= 6 and isinstance(t[5], dict):
                    for item in t[5].get("data") or []:
                        if isinstance(item, list) and len(item) >= 3 and isinstance(item[2], dict):
                            if item[1] == "event":
                                img = ((item[2].get("redraw") or {}).get("imageFile") or {}).get("file") or ""
                                il = img.strip().lower()
                                if il.startswith("ev"):
                                    refs.add(il)
    return refs


def _decrypt_pngs_via_garbro(
    items: list[tuple[str, bytes, int]],
    garbro_dir: Path,
) -> dict[str, Path]:
    """Batch-decrypt [(stem, raw_bytes, adler)] to temp PNGs via GARbro CxEncryption."""
    tmp_dir = Path(tempfile.mkdtemp(prefix="nine_cg_"))
    meta: list[dict[str, Any]] = []
    for stem, raw, adler in items:
        p = tmp_dir / f"{stem}.png"
        p.write_bytes(raw)
        meta.append({"stem": stem, "file": str(p), "hash": adler})
    meta_path = tmp_dir / "meta.json"
    meta_path.write_text(json.dumps(meta), encoding="utf-8")

    ps_script = tmp_dir / "dec.ps1"
    ps_script.write_text(
        f"""
$garDir = "{garbro_dir}"
[System.Reflection.Assembly]::LoadFrom("$garDir\\GameRes.dll") | Out-Null
[System.Reflection.Assembly]::LoadFrom("$garDir\\ArcFormats.dll") | Out-Null
$fs = [System.IO.File]::OpenRead("$garDir\\GameData\\Formats.dat")
[GameRes.FormatCatalog]::Instance.DeserializeScheme($fs)
$fs.Close()
$xp3 = New-Object GameRes.Formats.KiriKiri.Xp3Opener
$crypt = $xp3.Scheme.KnownSchemes["9 -Nine- Kokonotsu Kokonoka Kokonoiro"]
$meta = Get-Content "{meta_path}" | ConvertFrom-Json
foreach ($m in $meta) {{
    $buf = [System.IO.File]::ReadAllBytes($m.file)
    $entry = New-Object GameRes.Formats.KiriKiri.Xp3Entry
    $entry.Hash = [uint32]$m.hash
    $crypt.Decrypt($entry, 0, $buf, 0, $buf.Length)
    [System.IO.File]::WriteAllBytes($m.file, $buf)
}}
""",
        encoding="utf-8",
    )
    subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps_script)],
        check=True,
    )
    return {m["stem"]: Path(m["file"]) for m in meta}


def extract_all(
    game_dir: Path = DEFAULT_GAME_DIR,
    garbro_dir: Path = DEFAULT_GARBRO_DIR,
    psb_dir: Path = DEFAULT_PSB_DIR,
    out_dir: Path = DEFAULT_OUT_DIR,
    max_width: int = 1280,
    quality: int = 85,
    overwrite: bool = False,
) -> dict[str, Any]:
    ev_xp3 = game_dir / "evimage.xp3"
    if not ev_xp3.is_file():
        raise FileNotFoundError(f"evimage.xp3 not found: {ev_xp3}")

    entries = xp3z.read_index(ev_xp3)
    refs = _collect_referenced_evs(psb_dir)

    targets: list[tuple[str, dict[str, Any]]] = []
    for e in sorted(entries, key=lambda x: x["name"].lower()):
        nl = e["name"].lower()
        if not nl.endswith(".png"):
            continue
        stem = Path(nl).stem
        if not stem.startswith("ev"):
            continue
        if refs and stem not in refs:
            continue
        targets.append((stem, e))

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
        cw, ch = (497, 700)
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

    need_dec: list[tuple[str, bytes, int]] = []
    for stem, e in targets:
        dst_path = cg_dir / f"{stem}.jpg"
        if overwrite or not (dst_path.is_file() and dst_path.stat().st_size > 0):
            need_dec.append((stem, xp3z.read_entry(ev_xp3, e), e["adler"]))

    dec_paths: dict[str, Path] = {}
    if need_dec:
        dec_paths = _decrypt_pngs_via_garbro(need_dec, garbro_dir)

    assets: list[dict[str, Any]] = [cover_entry]
    groups: set[str] = set()
    extracted = 0

    for stem, _e in targets:
        dst_path = cg_dir / f"{stem}.jpg"
        if stem in dec_paths:
            with Image.open(dec_paths[stem]) as im:
                rgb_im = im.convert("RGB") if im.mode != "RGB" else im.copy()
                if rgb_im.width > max_width:
                    new_h = max(1, round(rgb_im.height * (max_width / rgb_im.width)))
                    resample = getattr(Image, "Resampling", Image).LANCZOS
                    rgb_im = rgb_im.resize((max_width, new_h), resample)
                rgb_im.save(dst_path, format="JPEG", quality=quality, optimize=True)
                w, h = rgb_im.size
            try:
                dec_paths[stem].unlink(missing_ok=True)
            except Exception:
                pass
            with Image.open(dst_path) as vim:
                vim.verify()
            with Image.open(dst_path) as vim:
                vim.load()
        else:
            with Image.open(dst_path) as im:
                im.verify()
            with Image.open(dst_path) as im:
                im.load()
                w, h = im.size
        extracted += 1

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
            "caption": f"9-nine-はるいろ · イベントCG {stem}",
            "is_cover": 0,
        })

    manifest = {
        "book_id": BOOK_ID,
        "candidates_total": len(targets),
        "extracted_cgs": extracted,
        "groups": len(groups),
        "has_cover": True,
        "cover": cover_entry["rel_path"],
        "assets": assets,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract 069-9 Nine Event CGs from evimage.xp3")
    parser.add_argument("--game-dir", type=Path, default=DEFAULT_GAME_DIR)
    parser.add_argument("--garbro-dir", type=Path, default=DEFAULT_GARBRO_DIR)
    parser.add_argument("--psb-dir", type=Path, default=DEFAULT_PSB_DIR)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()

    manifest = extract_all(
        args.game_dir, args.garbro_dir, args.psb_dir, args.out_dir, overwrite=args.overwrite
    )
    print(
        f"Extracted {manifest['extracted_cgs']} CGs ({manifest['groups']} groups) "
        f"-> {args.out_dir / 'manifest.json'}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
