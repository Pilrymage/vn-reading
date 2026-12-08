#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Fetch missing official VNDB cover images for all extracted books.

Reads `data/进度总表.json` and `data/vndb_details.json` (falling back to the
VNDB Kana API `https://api.vndb.org/kana/vn` if `image.url` is absent),
downloads each missing cover, converts it to RGB JPEG (max width 1280px,
quality=85, optimize=True) at `data/cg_assets/<book_id>/cover.jpg`, and
updates/creates `data/cg_assets/<book_id>/manifest.json` while preserving any
existing `cgs` / `assets` entries.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import requests
from PIL import Image

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
DATA_DIR = REPO_ROOT / "data"
PROGRESS_PATH = DATA_DIR / "进度总表.json"
VNDB_DETAILS_PATH = DATA_DIR / "vndb_details.json"
CG_ASSETS_DIR = DATA_DIR / "cg_assets"

if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import migrate_books  # noqa: E402

API = "https://api.vndb.org/kana/vn"
HEADERS = {"User-Agent": "vn-reading/0.1 (galgame text extraction research)"}
_PROXY = os.environ.get("VN_PROXY", "http://127.0.0.1:7897")
_ROUTES = [None, {"http": _PROXY, "https": _PROXY}] if _PROXY else [None]

PROTECTED_BOOKS = {"059-Tsukihime"}
MAX_WIDTH = 1280


def pick_best_root(rec_files: list[str]) -> str:
    stems = [Path(f).stem for f in rec_files]
    for suf in ("-named-tree", "-tree", "-story", "-named"):
        for s in stems:
            if s.endswith(suf):
                return s
    return stems[0]


def _query_vndb_images(vids: list[str]) -> dict[str, str]:
    """Batch query VNDB Kana API for `id,title,image.url`."""
    if not vids:
        return {}
    out: dict[str, str] = {}
    batch_size = 50
    for i in range(0, len(vids), batch_size):
        chunk = vids[i : i + batch_size]
        filters = ["or", *(["id", "=", vid] for vid in chunk)] if len(chunk) > 1 else ["id", "=", chunk[0]]
        body = {"filters": filters, "fields": "id,title,image.url", "results": len(chunk)}
        for attempt in range(6):
            proxies = _ROUTES[attempt % len(_ROUTES)]
            try:
                r = requests.post(API, json=body, headers=HEADERS, timeout=45, proxies=proxies)
                if r.status_code == 200:
                    for item in r.json().get("results", []):
                        vid = item.get("id")
                        url = (item.get("image") or {}).get("url")
                        if vid and url:
                            out[vid] = url
                    break
                if r.status_code == 429:
                    time.sleep(3 + attempt * 3)
                    continue
            except requests.RequestException:
                pass
            time.sleep(1.5 + attempt)
    return out


def _download_bytes(url: str) -> bytes:
    last_err = ""
    for attempt in range(6):
        proxies = _ROUTES[attempt % len(_ROUTES)]
        try:
            r = requests.get(url, headers=HEADERS, timeout=45, proxies=proxies)
            if r.status_code == 200 and r.content:
                return r.content
            if r.status_code == 429:
                time.sleep(3 + attempt * 3)
                continue
            last_err = f"http {r.status_code}"
        except requests.RequestException as exc:
            last_err = f"{type(exc).__name__}: {str(exc)[:120]}"
        time.sleep(1.0 + attempt)
    raise RuntimeError(f"download failed ({last_err})")


def _save_cover_jpeg(raw_bytes: bytes, dest: Path) -> tuple[int, int]:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(io.BytesIO(raw_bytes)) as im:
        if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
            rgba = im.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (255, 255, 255))
            bg.paste(rgba, mask=rgba.split()[3])
            rgb = bg
        elif im.mode != "RGB":
            rgb = im.convert("RGB")
        else:
            rgb = im.copy()

        w, h = rgb.size
        if w > MAX_WIDTH:
            new_h = max(1, round(h * MAX_WIDTH / w))
            rgb = rgb.resize((MAX_WIDTH, new_h), Image.Resampling.LANCZOS)
            w, h = rgb.size

        rgb.save(dest, format="JPEG", quality=85, optimize=True)
    return w, h


def _update_manifest(book_id: str, book_dir: Path, cover_rel: str, width: int, height: int) -> None:
    manifest_path = book_dir / "manifest.json"
    if manifest_path.is_file():
        manifest: dict[str, Any] = json.loads(manifest_path.read_text(encoding="utf-8"))
    else:
        manifest = {
            "book_id": book_id,
            "candidates_total": 0,
            "extracted_cgs": 0,
            "groups": 0,
            "has_cover": True,
            "cover": cover_rel,
            "deferred_reason": "",
            "cgs": [],
            "assets": [],
        }

    manifest["book_id"] = manifest.get("book_id") or book_id
    manifest["has_cover"] = True
    manifest["cover"] = cover_rel

    existing_assets = [
        a for a in (manifest.get("assets") or [])
        if not (a.get("is_cover") == 1 or a.get("asset_id") == "cover")
    ]
    cover_asset = {
        "asset_id": "cover",
        "group_id": "cover",
        "variant_idx": 0,
        "rel_path": cover_rel,
        "mime": "image/jpeg",
        "width": width,
        "height": height,
        "caption": f"{book_id} 封面",
        "is_cover": 1,
    }
    manifest["assets"] = [cover_asset, *existing_assets]
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")


def _has_existing_cover(book_dir: Path) -> bool:
    if not book_dir.is_dir():
        return False
    for p in book_dir.iterdir():
        if p.is_file() and p.stem.lower().startswith("cover") and p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp") and p.stat().st_size > 0:
            return True
    manifest_path = book_dir / "manifest.json"
    if manifest_path.is_file():
        m = json.loads(manifest_path.read_text(encoding="utf-8"))
        cov = m.get("cover") or ""
        if cov and (REPO_ROOT / cov).is_file():
            return True
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch missing VNDB covers for extracted books")
    parser.add_argument("--force", action="store_true", help="Re-download even if local cover exists")
    parser.add_argument("--dry-run", action="store_true", help="List missing covers without downloading")
    parser.add_argument("--books", nargs="*", help="Optional specific book_ids to fetch")
    args = parser.parse_args(argv)

    prog = json.loads(PROGRESS_PATH.read_text(encoding="utf-8"))
    extracted = [x for x in prog if x.get("extracted")]
    vndb_details = json.loads(VNDB_DETAILS_PATH.read_text(encoding="utf-8")) if VNDB_DETAILS_PATH.is_file() else {}

    targets: list[tuple[str, str | None]] = []
    want_set = set(args.books) if args.books else None

    for entry in extracted:
        rec_files = entry.get("record_files") or []
        if not rec_files:
            continue
        best_root = pick_best_root(rec_files)
        book_id = migrate_books.canonical_book_id(best_root)
        if book_id in PROTECTED_BOOKS:
            continue
        if want_set and book_id not in want_set:
            continue
        book_dir = CG_ASSETS_DIR / book_id
        if not args.force and _has_existing_cover(book_dir):
            continue
        targets.append((book_id, entry.get("vndb")))

    print(f"Found {len(targets)} books missing covers.")
    if args.dry_run:
        for bid, vid in targets:
            url = (vndb_details.get(vid) or {}).get("image", {}).get("url") if vid else None
            print(f"  [DRY] {bid} ({vid}) -> {url or 'NEED_API'}")
        return 0

    need_api_vids = [
        vid for _, vid in targets
        if vid and not ((vndb_details.get(vid) or {}).get("image", {}).get("url"))
    ]
    api_urls = _query_vndb_images(need_api_vids) if need_api_vids else {}

    ok_list: list[str] = []
    fail_list: list[tuple[str, str]] = []

    for bid, vid in targets:
        url = (vndb_details.get(vid) or {}).get("image", {}).get("url") if vid else None
        if not url and vid:
            url = api_urls.get(vid)
        if not url:
            reason = f"no image.url for vndb={vid}"
            print(f"[FAIL] {bid}: {reason}")
            fail_list.append((bid, reason))
            continue

        book_dir = CG_ASSETS_DIR / bid
        dest = book_dir / "cover.jpg"
        cover_rel = f"data/cg_assets/{bid}/cover.jpg"
        try:
            raw = _download_bytes(url)
            w, h = _save_cover_jpeg(raw, dest)
            _update_manifest(bid, book_dir, cover_rel, w, h)
            ok_list.append(bid)
            print(f"[OK] {bid} ({vid}): {w}x{h} -> {cover_rel}")
        except Exception as exc:
            reason = str(exc)
            print(f"[FAIL] {bid} ({vid}): {reason}")
            fail_list.append((bid, reason))

    print(f"\nSummary: {len(ok_list)}/{len(targets)} covers fetched, {len(fail_list)} failed.")
    for bid, reason in fail_list:
        print(f"  FAIL: {bid}: {reason}")
    return 0 if not fail_list else 1


if __name__ == "__main__":
    raise SystemExit(main())
