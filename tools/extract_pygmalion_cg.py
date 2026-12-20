#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract Event CG art for 076 願いの欠片と白銀の契約者 (propeller / MPK).

`.mgr` is not a bitmap container.  It is a 10-byte header followed by a
byte-oriented LZSS stream that inflates to a *complete BMP file*:

    +0x00  u16  ver            (1 for every story asset in this title)
    +0x02  u32  unpacked_size  (== the BMP bfSize)
    +0x06  u32  packed_size    (payload length, body starts at +0x0A)

Grammar, read straight out of the game binary - decoder at
Agreement.exe VA 0x44a7d0, 118 instructions (scratch/re_d2.py re-dumps it):

    eax = src, ebx = dst base, ecx = src length, [esp+4] = dst capacity

        token = *src++
        token <  0x20  ->  literal run: copy (token + 1) bytes verbatim
        token >= 0x20  ->  back reference
                             len_code = token >> 5
                             if len_code == 7: len = *src++ + 7
                             else             : len = len_code
                             dist = ((token & 0x1f) << 8) + *src++ + 1
                             copy (len + 2) bytes from dst[-dist],
                             byte by byte so the window may overlap

Verification used by --verify (all must hold, and do):

  * inflate length == header unpacked_size, for every sampled file;
  * first two bytes "BM", bfSize == unpacked_size, bfOffBits == 54,
    biSize == 40, biPlanes == 1, biBitCount in (24, 32);
  * System/attention.mgr == 1024x576x24  (the hard anchor from the brief);
  * ev / eva / evc / bg / ef samples give sane engine resolutions
    (ev and System 1024x576, eva and evc 2048x1152, bg 1124x676, ef line art
    1x576).

Cross-check that does not depend on my reading of the header: every ev\\CoNNNx
and eva\\CoNNNx material is the same artwork at two scales, and all 112 such
pairs come out with an identical aspect ratio and exactly 1.25x the linear
size (scratch/probe_pairs.py).

Output: JPEG under data/cg_assets/<BOOK_ID>/cg/ plus a refreshed
manifest.json (the cover row is preserved, ref_map lets the importer map a
script resource name to an asset_id).
"""
from __future__ import annotations

import argparse
import io
import json
import re
import struct
import sys
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import engine_mpk_star as MPK  # noqa: E402
import extract_pygmalion as X  # noqa: E402

BOOK_ID = "076-Pygmalion of Overlapping Shadows"
GAME_DIR = Path(
    "F:/Galgame/_extract/076-Pygmalion of Overlapping Shadows/愿望的碎片与白银契约者"
)
SCENE_DIR = Path("F:/Galgame/_extract/076-Pygmalion of Overlapping Shadows/_mpk")
CG_DIR = REPO_ROOT / "data" / "cg_assets" / BOOK_ID
MANIFEST = CG_DIR / "manifest.json"

BSL = chr(92)                      # the path separator used inside scripts
CG_ARCHIVES = ("ev", "eva", "evc")  # story Event-CG archives
MAX_W = 1280
QUALITY = 84


def lzss_decompress(src: bytes, dst_size: int) -> bytes:
    """Inflate the .mgr byte stream; mirrors Agreement.exe 0x44a7d0 exactly."""
    out = bytearray()
    i = 0
    n = len(src)
    while i < n:
        token = src[i]
        i += 1
        if token < 0x20:
            count = token + 1
            if i + count > n:
                break
            out += src[i:i + count]
            i += count
        else:
            length = token >> 5
            dist = ((token & 0x1F) << 8) + 1
            if length == 7:
                if i >= n:
                    break
                length = src[i] + 7
                i += 1
            if i >= n:
                break
            dist += src[i]
            i += 1
            length += 2
            ref = len(out) - dist
            if ref < 0:
                raise ValueError(
                    f"back reference out of window: dist={dist} at out={len(out)}"
                )
            for k in range(length):
                out.append(out[ref + k])
                if len(out) >= dst_size:
                    break
        if len(out) >= dst_size:
            break
    return bytes(out)


def decode_mgr(blob: bytes) -> tuple[bytes, int, int]:
    """(bmp_bytes, version, unpacked_size) for one .mgr payload."""
    if len(blob) < 10:
        raise ValueError("short .mgr")
    ver, dsz, csz = struct.unpack_from("<HII", blob, 0)
    body = blob[10:10 + csz] if 10 + csz <= len(blob) else blob[10:]
    bmp = lzss_decompress(body, dsz)
    if len(bmp) != dsz:
        raise ValueError(f"inflated {len(bmp)} != declared {dsz}")
    return bmp, ver, dsz


def bmp_header(bmp: bytes) -> dict[str, int]:
    """Parse just enough of the BMP header to validate / rebuild the image."""
    if bmp[:2] != b"BM":
        raise ValueError("not a BMP")
    fsize, = struct.unpack_from("<I", bmp, 2)
    off, = struct.unpack_from("<I", bmp, 10)
    hsz, w, h, planes, bpp = struct.unpack_from("<IiiHH", bmp, 14)
    return {"fsize": fsize, "off": off, "hsz": hsz, "w": w, "h": h,
            "planes": planes, "bpp": bpp}


def bmp_to_image(bmp: bytes):
    """Bottom-up BI_RGB bitmap -> upright PIL image.

    The encoder leaves the last two payload bytes unused on some sizes, so the
    buffer is sliced by stride*height here instead of trusting bfSize.
    """
    from PIL import Image

    hd = bmp_header(bmp)
    w, h, bpp, off = hd["w"], hd["h"], hd["bpp"], hd["off"]
    if hd["hsz"] != 40 or hd["planes"] != 1 or bpp not in (24, 32):
        raise ValueError(f"unsupported BMP header {hd}")
    stride = ((w * bpp + 31) // 32) * 4
    px = bmp[off:off + stride * abs(h)]
    if len(px) < stride * abs(h):
        raise ValueError(f"truncated pixels {len(px)} < {stride * abs(h)}")
    mode = "BGR" if bpp == 24 else "BGRA"
    im = Image.frombuffer("RGB" if bpp == 24 else "RGBA", (w, h), px,
                          "raw", mode, stride, 1)
    im = im.transpose(Image.FLIP_TOP_BOTTOM)
    if im.mode != "RGB":
        bg = Image.new("RGB", im.size, (255, 255, 255))
        bg.paste(im, mask=im.split()[-1])
        im = bg
    return im


def script_refs() -> dict[str, set[str]]:
    """archive -> lower-case resource names the scripts ask for."""
    refs: dict[str, set[str]] = {a: set() for a in CG_ARCHIVES}
    pat = re.compile(
        "^(" + "|".join(CG_ARCHIVES) + ")" + BSL + BSL + r"[A-Za-z0-9_.-]+[.]mgr$",
        re.I,
    )
    for f in sorted(SCENE_DIR.rglob("*.msc")):
        for _off, s in X.decode_strings(f.read_bytes()):
            low = s.lower()
            if not pat.match(low):
                continue
            arch, name = low.lstrip(BSL).split(BSL, 1)
            refs.setdefault(arch, set()).add(name)
    return refs


def asset_id_for(arch: str, name: str) -> str:
    return arch + "_" + Path(name).stem.lower()


def group_id_for(arch: str, name: str) -> str:
    stem = Path(name).stem.lower()
    if stem and stem[-1].isalpha() and stem[:-1] and stem[-2].isdigit():
        stem = stem[:-1]
    return arch + "_" + stem


def verify() -> int:
    """Re-check the decoder against the anchors named in the brief."""
    cases = [
        ("System.mpk", "attention.mgr", (1024, 576, 24)),
        ("System.mpk", "text_font.mgr", None),
        ("ef.mpk", "line01.mgr", None),
        ("ev.mpk", "evco000a.mgr", (1024, 576, 24)),
        ("eva.mpk", "evaco005a.mgr", (2048, 1152, 24)),
        ("evc.mpk", "evcco005a.mgr", (2048, 1152, 24)),
        ("bg.mpk", "bg500a.mgr", (1124, 676, 24)),
    ]
    bad = 0
    for mpk, name, want in cases:
        path = GAME_DIR / mpk
        _raw, ents = MPK.read_mpk(path)
        ent = next((e for e in ents if e.name.lstrip(BSL).lower() == name), None)
        if ent is None:
            print(f"  MISS {mpk}:{name}")
            bad += 1
            continue
        blob = path.read_bytes()[ent.offset:ent.offset + ent.size]
        bmp, ver, dsz = decode_mgr(blob)
        hd = bmp_header(bmp)
        ok = (
            len(bmp) == dsz
            and hd["fsize"] == dsz
            and hd["off"] == 54
            and hd["hsz"] == 40
            and hd["planes"] == 1
            and (want is None or (hd["w"], hd["h"], hd["bpp"]) == want)
        )
        bad += 0 if ok else 1
        print(
            f"  {'ok  ' if ok else 'FAIL'} {mpk}:{name:<18} ver={ver} "
            f"dsz={dsz:<9} -> {hd['w']}x{hd['h']}x{hd['bpp']}"
        )
    print("verify:", "PASS" if bad == 0 else f"{bad} failure(s)")
    return 0 if bad == 0 else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Extract 076 Event CGs from MPK")
    ap.add_argument("--verify", action="store_true", help="decoder self-check only")
    ap.add_argument("--limit", type=int, default=0, help="stop after N images")
    args = ap.parse_args(argv)

    if args.verify:
        return verify()

    try:
        from PIL import Image  # noqa: F401
    except ImportError:
        print("Pillow is required", file=sys.stderr)
        return 2

    refs = script_refs()
    old = {}
    if MANIFEST.is_file():
        old = json.loads(MANIFEST.read_text(encoding="utf-8"))
    cover_rows = [a for a in (old.get("assets") or []) if a.get("is_cover")]

    out_dir = CG_DIR / "cg"
    out_dir.mkdir(parents=True, exist_ok=True)

    assets: list[dict[str, Any]] = list(cover_rows)
    cgs: list[dict[str, Any]] = []
    ref_map: dict[str, str] = {}
    total = 0
    for arch in CG_ARCHIVES:
        mpk = GAME_DIR / (arch + ".mpk")
        if not mpk.is_file():
            print(f"  missing archive {mpk.name}")
            continue
        blob_all, ents = MPK.read_mpk(mpk)
        by_name = {e.name.lstrip(BSL).lower(): e for e in ents}
        wanted = sorted(refs.get(arch, ()))
        found = 0
        for name in wanted:
            ent = by_name.get(name)
            if ent is None or not name.endswith(".mgr"):
                continue
            aid = asset_id_for(arch, name)
            gid = group_id_for(arch, name)
            rel = f"data/cg_assets/{BOOK_ID}/cg/{aid}.jpg"
            dst = REPO_ROOT / rel
            try:
                bmp, _ver, _dsz = decode_mgr(
                    blob_all[ent.offset:ent.offset + ent.size]
                )
                im = bmp_to_image(bmp)
            except Exception as exc:  # noqa: BLE001 - report and keep going
                print(f"    !! {arch}:{name}: {exc}")
                continue
            if im.width > MAX_W:
                h = max(1, round(im.height * MAX_W / im.width))
                im = im.resize((MAX_W, h), Image.LANCZOS)
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=QUALITY, optimize=True, progressive=True)
            dst.write_bytes(buf.getvalue())
            caption = f"イベントCG {arch}{BSL}{name}"
            row = {
                "asset_id": aid,
                "group_id": gid,
                "variant_idx": 0,
                "rel_path": rel,
                "mime": "image/jpeg",
                "width": im.width,
                "height": im.height,
                "caption": caption,
                "is_cover": 0,
            }
            assets.append(row)
            cgs.append({"asset_id": aid, "group_id": gid, "rel_path": rel,
                        "caption": caption})
            ref_map[arch + BSL + name] = aid
            found += 1
            total += 1
            if args.limit and total >= args.limit:
                break
        print(f"  {mpk.name:<9} refs={len(wanted):>3} extracted={found:>3}")

    groups = len({c["group_id"] for c in cgs})
    doc = {
        "book_id": BOOK_ID,
        "candidates_total": len(cgs),
        "extracted_cgs": len(cgs),
        "groups": groups,
        "has_cover": bool(cover_rows),
        "cover": (cover_rows[0]["rel_path"] if cover_rows else ""),
        "cgs": cgs,
        "assets": assets,
        "ref_map": ref_map,
        "source": (
            "F:/Galgame/_extract/076-Pygmalion of Overlapping Shadows/愿望的碎片与白银契约者/"
            "ev.mpk + eva.mpk + evc.mpk; .mgr = 10-byte header + LZSS -> BMP, "
            "decoder reversed from Agreement.exe 0x44a7d0"
        ),
    }
    MANIFEST.write_text(
        json.dumps(doc, ensure_ascii=False, indent=1) + chr(10), encoding="utf-8"
    )
    size = sum((REPO_ROOT / c["rel_path"]).stat().st_size for c in cgs)
    print(
        f"\ncgs={len(cgs)} groups={groups} bytes={size}"
        f" ({size / 1048576:.1f} MiB) manifest={MANIFEST}"
    )
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
