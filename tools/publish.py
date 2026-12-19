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

import argparse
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


VARIANT_SUFFIXES = ("walkthrough", "tree", "story", "named", "fixed")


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
    by_row: dict[int, dict] = {}
    for p in plan:
        by_dir[f'{p["row"]:03d}-{_slug(p["title_en"], 48)}'] = p
        by_dir[f'{p["row"]:03d}-{_slug(p["title_en"], 48).lower()}'] = p
        if p.get("row") is not None:
            by_row[int(p["row"])] = p
    books = []
    seen_rows: set[str] = set()
    for rec_file in sorted(RECORDS.glob("*.json")):
        if any(rec_file.stem.endswith(f"-{s}") for s in VARIANT_SUFFIXES):
            row_key = rec_file.stem
        elif "-" in rec_file.stem[4:]:
            # a single-route variant of a full book; never dedupe against it
            row_key = rec_file.stem
        else:
            row_key = rec_file.stem.split("-", 1)[0]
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
        row_num = meta.get("row")
        if not meta:
            # Resolve row from story_graph:<row>-... or numeric prefix ^\d+-
            m_sg = re.match(r"^story_graph:(\d+)-", (d.get("file") or "").strip())
            if m_sg:
                row_num = int(m_sg.group(1))
            else:
                m_prefix = re.match(r"^(\d+)-", rec_file.stem) or re.match(r"^(\d+)-", d.get("root") or "")
                if m_prefix:
                    row_num = int(m_prefix.group(1))
            if row_num is not None:
                meta = by_row.get(row_num, {})
        books.append(
            {
                "stem": rec_file.stem,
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
                "row": meta.get("row") if meta else row_num,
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


def resolve_target(b: dict, library: Path) -> tuple[Path, Path, str, str, str]:
    """Compute (book_dir, epub_path, title, author, variant) for one collected book."""
    folder = library / b["folder"]
    # A variant of the same game (a route book, walkthrough, the tree edition,
    # a story re-ordering) must get its own directory *and* its own filename,
    # otherwise it silently overwrites the flat edition with the same title.
    variant = b.get("route") or ""
    if not variant:
        for suffix in VARIANT_SUFFIXES:
            if b["root"].endswith("-" + suffix) or b.get("stem", "").endswith("-" + suffix):
                variant = suffix
                break
    if b["row"] is not None:
        dirname = f'{b["row"]:03d}-{safe(b["title_en"])}'
        if variant:
            dirname += f'-{safe(variant)}'
        book_dir = folder / dirname
    else:
        dirname = safe(b["title_en"])
        if variant and not dirname.endswith(f'-{safe(variant)}'):
            dirname += f'-{safe(variant)}'
        book_dir = folder / dirname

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
    return book_dir, out, title, author, variant


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Publish record JSONs to Calibre EPUB library.")
    parser.add_argument("library", nargs="?", type=Path, default=Path("F:/Galgame/Calibre"))
    parser.add_argument("--dry-run", action="store_true", help="Print resolved targets without writing files")
    parser.add_argument("--filter", default="", help="Only process books whose stem/root/title contains this substring")
    args = parser.parse_args(argv)

    library: Path = args.library
    books = collect()
    if args.filter:
        needle = args.filter.lower()
        books = [
            b for b in books
            if needle in b.get("stem", "").lower()
            or needle in b["root"].lower()
            or needle in b["title_en"].lower()
        ]
    written = Counter()
    seen_targets: set[Path] = set()
    for b in books:
        book_dir, out, title, author, variant = resolve_target(b, library)
        resolved_out = out.resolve()
        if resolved_out in seen_targets:
            print(f"  [WARN collision] {b.get('stem', b['root'])} -> {out}")
        seen_targets.add(resolved_out)
        if args.dry_run:
            written[b["folder"]] += 1
            print(
                f'  [dry-run] row={b["row"]} variant={variant or "flat":<11} '
                f'[{b["folder"]}] {book_dir.name}/{out.name}  title={title}'
            )
            continue
        book_dir.mkdir(parents=True, exist_ok=True)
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
