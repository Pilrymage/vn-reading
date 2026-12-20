# -*- coding: utf-8 -*-
"""Extract real Event CGs for 090-Nanairo Reincarnation from the uncensored CG pack.

Where the CGs are
-----------------
The game folder holds 'nanairo_uncen.pck' (171,798,515 B): an EVB container
('EVB\0' + node table + concatenated payload) with 218 entries, read by
tools/engine_arc_evb.py.  Its names are the CG ids themselves:

    HG######.AKB            a CG still (151 entries, some with _h0N variants)
    CG_HG######_H0.AKB      a composited CG scene (34 entries)
    SCENE_THUMB###.AKB      gallery thumbnails      -> skipped (pure UI)
    CGMODE_THM##.AKB        gallery thumbs          -> skipped (pure UI)
    SC_SP#.AKB / OJISAN##.AKB                       -> skipped / kept as CG

The scripts display a CG with '0x33 "hg######[_h##].akb"'.  In the Chinese
patch 543 distinct names are pushed 9,093 times; 148 of their bases exist in
this pack, and those are the ones mounted inline.

Decoding
--------
.AKB is Silky's own image format.  GameRes (GARbro) is installed at
F:/Galgame/_tools/garbro/app and is driven from PowerShell exactly like
tools/extract_adabana_cg.py does; PIL then trims and re-encodes to JPEG.

Output: data/cg_assets/090-Nanairo Reincarnation/*.jpg + manifest.json,
where every asset also records the script refs that display it, so the
importer can mount the image at the real instruction.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any

from PIL import Image, ImageStat

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import engine_arc_evb as EVB  # noqa: E402
import import_nanairo_graph as IG  # noqa: E402

BOOK_ID = "090-Nanairo Reincarnation"
GAME_DIR = Path("F:/Galgame/_extract/090-Nanairo Reincarnation/ないろリンカネーション")
UNCEN_PCK = GAME_DIR / "nanairo_uncen.pck"
OUT_DIR = REPO_ROOT / "data" / "cg_assets" / BOOK_ID
MANIFEST = OUT_DIR / "manifest.json"
GARBRO_APP = Path("F:/Galgame/_tools/garbro/app")

MAX_WIDTH = 1280
JPEG_QUALITY = 82
MIN_W = 400
MIN_H = 300
MAX_CG = 120

_CGNAME_RE = re.compile("^(?:CG_)?(HG\\d+)(?:_(H\\d+))?\\.AKB$", re.I)


def read_cg_pack(path: Path) -> dict[str, bytes]:
    """{name: raw .AKB bytes} from the uncensored EVB CG pack.

    The node table's size sum leaves 230 bytes unaccounted at the tail, so
    tiling from 'file - sum(sizes)' lands 230 bytes late.  Rather than guess,
    the layout is accepted only when every record starts with the container's
    own 'AKB ' magic -- that self-check passes 218/218 at slack 230 and 0/218
    at slack 0, which is what fixes the base.
    """
    blob = path.read_bytes()
    rows = EVB.nodes(blob)
    if not rows:
        raise SystemExit("no EVB nodes in " + str(path))
    total = sum(r[1] for r in rows)
    for slack in (0, 230, 46, 92, 184, 368, 460):
        base = len(blob) - total - slack
        if base < 0:
            continue
        pos, ok = base, 0
        for _n, size, _e in rows:
            if blob[pos:pos + 4] == b"AKB ":
                ok += 1
            pos += size
        if ok == len(rows):
            out: dict[str, bytes] = {}
            pos = base
            for name, size, _e in rows:
                out[name] = blob[pos:pos + size]
                pos += size
            return out
    raise SystemExit("cannot tile " + str(path) + ": no slack makes every record start with 'AKB '")


def _script_refs() -> dict[str, list[str]]:
    """{cg base id (lowercase, e.g. 'hg020203'): [script refs that push it]}."""
    try:
        scripts = IG.load_scripts()
    except Exception as exc:  # pragma: no cover
        print("  ! cannot read scripts:", exc)
        return {}
    refs: dict[str, set[str]] = defaultdict(set)
    for _name, toks in scripts.items():
        for t in toks:
            if t[2] != "PSTR":
                continue
            s = IG._dec(t[3]).lower()
            if not s.endswith(".akb"):
                continue
            m = _CGNAME_RE.match(s.upper().replace(".AKB", ".AKB"))
            if not m:
                continue
            refs[m.group(1).lower()].add(s)
    return {k: sorted(v) for k, v in refs.items()}


def _select(entries: dict[str, bytes], refs: dict[str, list[str]]) -> list[str]:
    """Pick CGs to extract: only ids the scripts really display, 2 per group."""
    by_grp: dict[str, list[str]] = defaultdict(list)
    for name in entries:
        m = _CGNAME_RE.match(name.upper())
        if not m:
            continue
        base = m.group(1).lower()
        if base not in refs:
            continue
        grp = base[:8]
        by_grp[grp].append(name)
    chosen: list[str] = []
    for depth in range(3):
        for grp in sorted(by_grp):
            lst = sorted(by_grp[grp])
            if depth < len(lst):
                chosen.append(lst[depth])
                if len(chosen) >= MAX_CG:
                    return chosen
    return chosen


def _decode_akb_batch(akb_files: list[Path], png_dir: Path) -> None:
    png_dir.mkdir(parents=True, exist_ok=True)
    ps_script = png_dir / "_decode_akb.ps1"
    ps_script.write_text(
        'Add-Type -Path "' + str(GARBRO_APP / "GameRes.dll") + '"\n'
        'Add-Type -Path "' + str(GARBRO_APP / "ArcFormats.dll") + '"\n'
        'Add-Type -AssemblyName PresentationCore\n'
        '$fmt = [GameRes.Formats.Silky.AkbFormat]::new()\n'
        'Get-ChildItem -Path "' + str(png_dir.parent / "akb") + '" -Filter "*.akb" | ForEach-Object {\n'
        '    $dst = Join-Path "' + str(png_dir) + '" ($_.BaseName + ".png")\n'
        '    if (Test-Path $dst) { return }\n'
        '    $s = [GameRes.BinaryStream]::FromFile($_.FullName)\n'
        '    try {\n'
        '        $meta = $fmt.ReadMetaData($s)\n'
        '        if ($null -eq $meta) { Write-Host ("NOMETA " + $_.Name); return }\n'
        '        $s.Position = 0\n'
        '        $img = $fmt.Read($s, $meta)\n'
        '        $enc = [System.Windows.Media.Imaging.PngBitmapEncoder]::new()\n'
        '        $enc.Frames.Add([System.Windows.Media.Imaging.BitmapFrame]::Create($img.Bitmap))\n'
        '        $fs = [IO.File]::OpenWrite($dst)\n'
        '        try { $enc.Save($fs) } finally { $fs.Dispose() }\n'
        '    } catch { Write-Host ("FAIL " + $_.Name + " " + $_.Exception.Message) }\n'
        '    finally { $s.Dispose() }\n'
        '}\n',
        encoding="utf-8",
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps_script)],
        check=True,
    )


def _cover_asset() -> dict[str, Any] | None:
    if not MANIFEST.is_file():
        return None
    try:
        old = json.loads(MANIFEST.read_text(encoding="utf-8"))
    except Exception:
        return None
    for a in old.get("assets") or []:
        if a.get("is_cover"):
            return a
    return None


def main() -> int:
    global MAX_CG
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=MAX_CG)
    ap.add_argument("--no-write", action="store_true")
    args = ap.parse_args()

    MAX_CG = args.limit

    if not UNCEN_PCK.is_file():
        raise SystemExit("missing " + str(UNCEN_PCK))
    if not (GARBRO_APP / "ArcFormats.dll").is_file():
        raise SystemExit("missing GARbro at " + str(GARBRO_APP))

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    entries = read_cg_pack(UNCEN_PCK)
    print("container entries:", len(entries))
    refs = _script_refs()
    print("distinct CG bases pushed by scripts:", len(refs))
    chosen = _select(entries, refs)
    print("selected:", len(chosen))

    todo = []
    for name in chosen:
        m = _CGNAME_RE.match(name.upper())
        aid = (Path(name).stem).lower()
        dst = OUT_DIR / (aid + ".jpg")
        if dst.is_file() and dst.stat().st_size > 0:
            continue
        todo.append((name, aid, dst))
    print("need decoding:", len(todo))

    if todo:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            akb_dir = tmp_dir / "akb"
            png_dir = tmp_dir / "png"
            akb_dir.mkdir()
            for name, _aid, _dst in todo:
                (akb_dir / (Path(name).stem + ".akb")).write_bytes(entries[name])
            _decode_akb_batch([akb_dir / (Path(n).stem + ".akb") for n, _a, _d in todo], png_dir)
            ok = 0
            for name, aid, dst in todo:
                png = png_dir / (Path(name).stem + ".png")
                if not png.is_file():
                    continue
                with Image.open(png) as im:
                    if im.width < MIN_W or im.height < MIN_H:
                        continue
                    rgb = im.convert("RGB")
                    if max(ImageStat.Stat(rgb.resize((64, 64))).stddev) < 4.0:
                        continue
                    if rgb.width > MAX_WIDTH:
                        nh = max(1, round(rgb.height * (MAX_WIDTH / rgb.width)))
                        rgb = rgb.resize((MAX_WIDTH, nh), getattr(Image, "Resampling", Image).LANCZOS)
                    rgb.save(dst, format="JPEG", quality=JPEG_QUALITY, optimize=True)
                    ok += 1
            print("decoded:", ok, "/", len(todo))

    # manifest
    assets: list[dict[str, Any]] = []
    cover = _cover_asset()
    if cover:
        assets.append(cover)
    groups: dict[str, list[str]] = defaultdict(list)
    for name in chosen:
        aid = Path(name).stem.lower()
        jpg = OUT_DIR / (aid + ".jpg")
        if not (jpg.is_file() and jpg.stat().st_size > 0):
            continue
        m = _CGNAME_RE.match(name.upper())
        base = m.group(1).lower()
        grp = base[:8]
        groups[grp].append(aid)
        with Image.open(jpg) as im:
            w, h = im.size
        assets.append({
            "asset_id": aid,
            "group_id": grp,
            "variant_idx": len(groups[grp]) - 1,
            "rel_path": f"data/cg_assets/{BOOK_ID}/{aid}.jpg",
            "mime": "image/jpeg",
            "width": w,
            "height": h,
            "caption": f"{BOOK_ID} Event CG {Path(name).stem}",
            "script_refs": refs.get(base, []),
        })

    cg_n = len(assets) - (1 if cover else 0)
    manifest = {
        "book_id": BOOK_ID,
        "candidates_total": len(chosen),
        "extracted_cgs": cg_n,
        "groups": len(groups),
        "has_cover": bool(cover),
        "cover": (cover or {}).get("rel_path", ""),
        "deferred_reason": "",
        "source": str(UNCEN_PCK),
        "cgs": sorted(groups),
        "assets": assets,
    }
    print(f"assets={len(assets)} (cg={cg_n}, groups={len(groups)})")
    if not args.no_write:
        MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        print("wrote", MANIFEST)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
