#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Emit EPUBs into a Calibre-friendly library laid out by classification.

Layout produced:

    <library>/
        剧情向-知名/
            <NNN>-<Title>/
                <Title>.epub          the book
                metadata.opf          Calibre sidecar (title/author/series/tag)
        剧情向-小众/ …

Calibre treats the folder name as a *tag* when you point a library at it and
run "Add books from directories, including sub-directories". An OPF sidecar
makes the classification, VNDB id and target folder survive the import even if
the folder tag is ignored.
"""
from __future__ import annotations

import html
import json
import re
import sys
from collections import Counter
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
RECORDS = DATA / "nitro_records"

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_epub  # noqa: E402

# The publisher used to hard-code "Nitro+" because that was the only engine with
# a working backend. Records now carry their engine, so the credit follows the
# data instead of the writer.
AUTHOR = {
    "nitroplus": "Nitro+",
    "nscripter": "",
    "kirikiri": "",
    "reallive": "Key",
    "avg32": "Key / Tactics",
    "liarsoft": "Liar-soft",
    "minori": "minori",
    "paz": "minori",
    "mages": "MAGES.",
    "cpk": "MAGES.",
    "unity": "",
    "advhd": "WillPlus",
    "pfs": "WillPlus",
    "ypf": "YU-RIS",
    "renpy": "",
    "cs2": "Frontwing / Laplacian",
}


def safe(name: str, limit: int = 70) -> str:
    """A filename Calibre and Windows both accept."""
    return _slug(name, limit)


def _slug(name: str, limit: int = 70) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name or "")
    name = re.sub(r"\s+", " ", name).strip(" .")
    return name[:limit].strip(" .") or "untitled"


def infer_engine(file: str, root: str) -> str:
    """Recover the engine for records written before `engine` was recorded.

    The `file` string already names the source, so the mapping is mechanical;
    keeping it here means old record files do not have to be re-extracted just
    to gain a metadata field.
    """
    f = (file or "").lower()
    if f.startswith("renpy:"):
        return "renpy"
    for prefix, engine in (
        ("nscripter-route", "nscripter"),
        ("nscripter-tree", "nscripter"),
        ("nscripter-story", "nscripter"),
        ("nscripter", "nscripter"),
        ("kirikiri", "kirikiri"),
        ("nitroplus", "nitroplus"),
        ("reallive", "reallive"),
        ("avg32", "avg32"),
        ("liarsoft", "liarsoft"),
        ("minori", "minori"),
        ("paz", "minori"),
        ("mages", "mages"),
        ("cpk", "mages"),
        ("unity", "unity"),
        ("advhd", "advhd"),
        ("pfs", "advhd"),
        ("ypf", "ypf"),
        ("cs2", "cs2"),
        ("real", "reallive"),
        ("avg", "avg32"),
        ("xp3", "kirikiri"),
    ):
        if f.startswith(prefix):
            return engine
    if f.endswith(".xp3"):
        return "kirikiri"
    if "cript.pak" in f or "pk2" in f or f == "gbk":
        return "nitroplus"
    if f in ("script.chs", "script.dat", "script.pak"):
        return "nitroplus"
    if "nscript" in f:
        return "nscripter"
    return ""


def collect() -> list[dict]:
    plan = json.loads((DATA / "download_plan.json").read_text(encoding="utf-8"))
    # extraction folders are named "<row:03d>-<slug(title,48)>" by fetch.py
    by_dir = {}
    for p in plan:
        by_dir[f'{p["row"]:03d}-{_slug(p["title_en"], 48)}'] = p
        by_dir[f'{p["row"]:03d}-{_slug(p["title_en"], 48).lower()}'] = p
    books = []
    seen_rows: set[str] = set()
    for rec_file in sorted(RECORDS.glob("*.json")):
        row_key = rec_file.stem.split("-", 1)[0]
        if rec_file.stem.endswith("-tree"):
            row_key = rec_file.stem
        elif "-" in rec_file.stem[4:]:
            # a single-route variant of a full book; never dedupe against it
            row_key = rec_file.stem
        if row_key in seen_rows:
            # the same game extracted under two slug spellings: keep the first
            print(f"  [skip duplicate] {rec_file.stem}")
            continue
        seen_rows.add(row_key)
        d = json.loads(rec_file.read_text(encoding="utf-8"))
        # A record file may exist purely as a failure report (an agent writing
        # `failed` + byte-level evidence). Publishing it would hand the reader an
        # empty book, so a record with no body text never becomes an EPUB.
        if not any(r.get("kind") in ("speech", "narration", "choice", "text") and (r.get("text") or "").strip()
                   for r in d.get("records") or []):
            print(f"  [skip empty] {rec_file.stem}")
            continue
        meta = by_dir.get(d["root"], {})
        if not meta:
            # fall back to the numeric row prefix
            prefix = d["root"].split("-", 1)[0]
            meta = next((p for p in plan if f'{p["row"]:03d}' == prefix), {})
        books.append(
            {
                "root": d["root"],
                "file": d["file"],
                "tag": d.get("tag"),
                "codec": d.get("codec"),
                "coverage": d.get("coverage"),
                "route": d.get("route"),
                "book_title": d.get("title"),
                "cover": d.get("cover"),
                "engine": d.get("engine") or infer_engine(d.get("file", ""), d["root"]),
                "records": d["records"] + (d.get("status") or []),
                "title_en": meta.get("title_en") or d["root"],
                "title_ja": meta.get("title_ja") or "",
                "vndb": meta.get("vndb") or "",
                "folder": meta.get("folder") or "其他",
                "cat": meta.get("cat") or "",
                "fame": meta.get("fame") or "",
                "row": meta.get("row"),
            }
        )
    return books


def opf(meta: dict) -> str:
    def esc(x: str) -> str:
        return html.escape(x or "", quote=True)

    tags = [t for t in (meta.get("folder"), meta.get("cat"), meta.get("fame")) if t]
    tag_xml = "".join(
        f"<dc:subject>{esc(t)}</dc:subject>\n" for t in tags
    )
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="2.0" '
        'unique-identifier="uuid_id">\n'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:opf="http://www.idpf.org/2007/opf">\n'
        f"<dc:title>{esc(meta['title'])}</dc:title>\n"
        f"<dc:creator opf:role=\"aut\">{esc(meta.get('author') or 'Unknown')}</dc:creator>\n"
        "<dc:language>zh</dc:language>\n"
        f"{tag_xml}"
        f"<dc:identifier id=\"uuid_id\">{esc(meta.get('uid') or '')}</dc:identifier>\n"
        f"<dc:source>{esc(meta.get('vndb') or '')}</dc:source>\n"
        f"<dc:description>{esc(meta.get('description') or '')}</dc:description>\n"
        "</metadata>\n</package>\n"
    )


def main() -> int:
    library = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("F:/Galgame/Calibre")
    books = collect()
    written = Counter()
    for b in books:
        folder = library / b["folder"]
        # A variant of the same game (a route book, the tree edition, a story
        # re-ordering) must get its own directory *and* its own filename,
        # otherwise it silently overwrites the flat edition with the same title.
        variant = b.get("route") or ""
        if not variant:
            for suffix in ("tree", "story", "named", "fixed"):
                if b["root"].endswith("-" + suffix):
                    variant = suffix
                    break
        dirname = f'{b["row"]:03d}-{safe(b["title_en"])}'
        if variant:
            dirname += f'-{safe(variant)}'
        book_dir = folder / dirname if b["row"] else folder / safe(b["title_en"])
        book_dir.mkdir(parents=True, exist_ok=True)
        title = b.get("book_title") or b["title_en"]
        if b["title_ja"] and not b.get("book_title"):
            title = f'{b["title_en"]} ({b["title_ja"]})'
        if variant:
            title = f'{title}（{variant}）'
        epub_name = safe(b["title_en"])
        if variant:
            epub_name += f'-{safe(variant)}'
        out = book_dir / f'{epub_name}.epub'
        author = AUTHOR.get(b.get("engine"), "Nitro+") or b["title_en"]
        make_epub.build(
            b["records"],
            out,
            title=title,
            author=author,
            source=f'VNDB {b["vndb"]}',
            cover=b.get("cover"),
        )
        (book_dir / "metadata.opf").write_text(
            opf(
                {
                    "title": title,
                    "author": author,
                    "folder": b["folder"],
                    "cat": b["cat"],
                    "fame": b["fame"],
                    "vndb": f'https://vndb.org/{b["vndb"]}' if b["vndb"] else "",
                    "uid": f'vndb:{b["vndb"]}',
                    "description": (
                        f'源脚本 {b["file"]}（{b["tag"]}，codec={b["codec"]}，引擎 {b.get("engine") or "?"}），'
                        f'共 {len(b["records"])} 段对白。'
                    ),
                }
            ),
            encoding="utf-8",
        )
        written[b["folder"]] += 1
        print(f'  [{b["folder"]}] {out.name}  {out.stat().st_size//1024} KiB  ({len(b["records"])} 段)')
    print()
    for folder, n in sorted(written.items()):
        print(f"  {folder:<12} {n} 本")
    print(f"\n库位置: {library}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
