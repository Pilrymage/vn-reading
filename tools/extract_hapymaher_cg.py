#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract Hapymaher (CMVS / CPZ5) Event CGs from data/pack/event.cpz.

Why this is not a pure-Python job: event.cpz stores event/ev_*.pb3 payloads and
PB3 is Purple's own composited image container ("PB3B5" header, per-channel
LZ/Huffman layers, 1280x720 Bgr32 out).  A 2.0 MB payload carries zero JPEG SOI
markers, so there is no stream to carve: decoding needs a real PB3 reader.  The
repo has none yet for this family, so this script drives the *local* GARbro
CMVS/PB3 assemblies (ArcFormats.dll -> GameRes.Formats.Purple.CpzOpener /
Pb3Format) through PowerShell, then does the sizing, JPEG encode and manifest
work in Python.

    python tools/extract_hapymaher_cg.py            # extract + write manifest
    python tools/extract_hapymaher_cg.py --per-family 2
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from collections import Counter, OrderedDict
from pathlib import Path

BOOK_ID = "026-Hapymaher"
REPO = Path(__file__).resolve().parent.parent
OUT_DIR = REPO / "data" / "cg_assets" / BOOK_ID
PACK = Path("F:/Galgame/_extract/026-Hapymaher/ハピメア/data/pack/event.cpz")
GARBRO = Path("F:/Galgame/_tools/garbro/app")

FAMILIES = OrderedDict([
    ("ali", "鳥海有栖"),
    ("sak", "蓮乃咲"),
    ("yayo", "弥生・Ｂ・ルートウィッジ"),
    ("kei", "平坂景子"),
    ("mai", "舞亜"),
    ("ma", "舞亜"),
    ("mes", "メア"),
])
PER_FAMILY = 3
MAX_W = 800

PS_TEMPLATE = """
$ErrorActionPreference = 'Stop'
$dir = '{garbro}'
Set-Location $dir
Add-Type -Path "$dir/GameRes.dll"
Add-Type -Path "$dir/ArcFormats.dll"
Add-Type -AssemblyName PresentationCore
$cat = [GameRes.FormatCatalog]::Instance
$fs = [System.IO.File]::OpenRead("$dir/GameData/Formats.dat")
try {{ $cat.DeserializeScheme($fs) }} finally {{ $fs.Close() }}
$job = Get-Content -Raw -LiteralPath '{job}' | ConvertFrom-Json
$opener = New-Object GameRes.Formats.Purple.CpzOpener
$av = New-Object GameRes.ArcView($job.pack)
$arc = $opener.TryOpen($av)
if ($arc -eq $null) {{ Write-Error 'CPZ5 open failed'; exit 2 }}
if ($job.list) {{ $arc.Dir | ForEach-Object {{ Write-Host ("E " + $_.Name) }}; exit 0 }}
New-Item -ItemType Directory -Force -Path $job.out | Out-Null
$byName = @{{}}
foreach ($e in $arc.Dir) {{ $byName[$e.Name] = $e }}
foreach ($name in $job.names) {{
    $e = $byName[$name]
    if ($e -eq $null) {{ Write-Host "MISSING $name"; continue }}
    $dec = $arc.OpenImage($e)
    if ($dec -eq $null) {{ Write-Host "NODECODER $name"; continue }}
    $img = $dec.get_Image()
    $bmp = $img.Bitmap
    $safe = ($name -replace '[^A-Za-z0-9_.-]', '_')
    $path = Join-Path $job.out ($safe + '.png')
    $enc = New-Object System.Windows.Media.Imaging.PngBitmapEncoder
    $enc.Frames.Add([System.Windows.Media.Imaging.BitmapFrame]::Create($bmp))
    $fo = [System.IO.File]::Create($path)
    try {{ $enc.Save($fo) }} finally {{ $fo.Close() }}
    Write-Host ("OK {{0}} {{1}}x{{2}}" -f $name, $bmp.PixelWidth, $bmp.PixelHeight)
    $dec.Dispose()
}}
"""


def run_ps(ps1: Path) -> str:
    proc = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if proc.returncode != 0:
        raise SystemExit("powershell failed (%s):\n%s\n%s" % (proc.returncode, proc.stdout, proc.stderr))
    return proc.stdout


def _job(pack: Path, names: list, out: str, listing: bool) -> str:
    with tempfile.TemporaryDirectory() as td:
        job = Path(td) / "job.json"
        job.write_text(json.dumps({"pack": str(pack), "names": names, "out": out, "list": listing}),
                       encoding="utf-8")
        ps1 = Path(td) / "run.ps1"
        ps1.write_text(PS_TEMPLATE.format(garbro=str(GARBRO), job=str(job)), encoding="utf-8")
        return run_ps(ps1)


def list_entries(pack: Path) -> list:
    out = _job(pack, [], "", True)
    return [ln[2:].strip() for ln in out.splitlines() if ln.startswith("E ")]


def export(pack: Path, names: list, out_dir: Path) -> list:
    out = _job(pack, names, str(out_dir), False)
    done = []
    for ln in out.splitlines():
        m = re.match(r"OK (\S+) ([0-9]+)x([0-9]+)", ln)
        if m:
            done.append((m.group(1), int(m.group(2)), int(m.group(3))))
        elif ln.startswith(("MISSING", "NODECODER")):
            print("   ", ln)
    return done


def pick(names: list, per_family: int) -> "OrderedDict[str, list]":
    fam = OrderedDict((k, []) for k in FAMILIES)
    for n in sorted(names):
        m = re.match(r"event[^A-Za-z0-9]ev_([a-z]+)([0-9]+)", n)
        if not m:
            continue
        key = m.group(1)
        if key in fam and len(fam[key]) < per_family:
            fam[key].append(n)
    return OrderedDict((k, v) for k, v in fam.items() if v)


def main() -> int:
    ap = argparse.ArgumentParser(description="Extract Hapymaher event CGs from event.cpz")
    ap.add_argument("--pack", type=Path, default=PACK)
    ap.add_argument("--out", type=Path, default=OUT_DIR)
    ap.add_argument("--per-family", type=int, default=PER_FAMILY)
    args = ap.parse_args()

    from PIL import Image

    names = list_entries(args.pack)
    print("event.cpz entries: %d" % len(names))
    pref = Counter(m.group(1) for m in (re.match(r"event[^A-Za-z0-9]ev_([a-z]+)", n) for n in names) if m)
    print("  families:", dict(pref.most_common(12)))
    fam = pick(names, args.per_family)
    chosen = [n for v in fam.values() for n in v]
    print("  exporting %d CG(s): %s" % (len(chosen), [Path(n.replace(chr(92), "/")).stem for n in chosen]))

    args.out.mkdir(parents=True, exist_ok=True)
    raw = args.out / "_raw"
    raw.mkdir(exist_ok=True)
    done = export(args.pack, chosen, raw)

    assets = []
    for j, (name, w, h) in enumerate(done):
        stem = Path(name.replace(chr(92), "/")).stem
        m = re.match(r"ev_([a-z]+)([0-9]+)(.*)", stem)
        fam_key = m.group(1) if m else "misc"
        who = FAMILIES.get(fam_key, fam_key)
        flat = re.sub(r"[^A-Za-z0-9_.-]", "_", name)
        src = raw / (flat + ".png")
        if not src.exists():
            print("    missing export:", src.name)
            continue
        img = Image.open(src).convert("RGB")
        if img.width > MAX_W:
            img = img.resize((MAX_W, round(img.height * MAX_W / img.width)), Image.LANCZOS)
        dst = args.out / ("cg_" + stem + ".jpg")
        img.save(dst, "JPEG", quality=86, optimize=True)
        src.unlink(missing_ok=True)
        assets.append({
            "asset_id": stem,
            "group_id": "%s%s" % (fam_key, m.group(2) if m else str(j)),
            "variant_idx": 0,
            "rel_path": dst.as_posix().replace(REPO.as_posix() + "/", ""),
            "mime": "image/jpeg",
            "width": img.width,
            "height": img.height,
            "caption": "イベントCG %s（%s）" % (stem, who),
            "is_cover": 0,
        })
    try:
        raw.rmdir()
    except OSError:
        pass

    manifest = args.out / "manifest.json"
    cover_asset = None
    if manifest.exists():
        old = json.loads(manifest.read_text(encoding="utf-8"))
        cover_asset = next((a for a in old.get("assets", []) if a.get("is_cover") == 1), None)
    if not cover_asset:
        cover_asset = {
            "asset_id": "cover", "group_id": "cover", "variant_idx": 0,
            "rel_path": "data/cg_assets/%s/cover.jpg" % BOOK_ID,
            "mime": "image/jpeg", "width": 411, "height": 560,
            "caption": "%s 封面" % BOOK_ID, "is_cover": 1,
        }
    payload = {
        "book_id": BOOK_ID,
        "candidates_total": len(names),
        "extracted_cgs": len(assets),
        "groups": len({a["group_id"] for a in assets}),
        "has_cover": True,
        "cover": cover_asset["rel_path"],
        "deferred_reason": "",
        "cgs": [{"asset_id": a["asset_id"], "group_id": a["group_id"],
                 "rel_path": a["rel_path"], "caption": a["caption"]} for a in assets],
        "assets": [cover_asset] + assets,
        "source": "F:/Galgame/_extract/026-Hapymaher/ハピメア/data/pack/event.cpz (CPZ5, PB3 via GARbro)",
    }
    manifest.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print("manifest: %d asset(s) -> %s" % (len(payload["assets"]), manifest))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
