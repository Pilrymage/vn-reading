#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Build `059-Tsukihime-tree.json` and `out/Tsukihime-tree.epub` via StoryGraphDB.

Workflow:
  1. Parse `0.txt` and import/update `book_id="059-Tsukihime"` in
     `data/story_graphs.sqlite` (unless `--no-import` is passed).
  2. Compile the directed multigraph via generic `graph_compile.compile_book()`.
  3. Emit `data/nitro_records/059-Tsukihime-tree.json` via `emit.write_book()`.
  4. Build `out/Tsukihime-tree.epub` via `make_epub.build()`.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
ROOT_DIR = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import emit  # noqa: E402
import graph_compile  # noqa: E402
import import_tsukihime_graph  # noqa: E402
import make_epub  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

DEFAULT_EPUB_PATH = ROOT_DIR / "out" / "Tsukihime-tree.epub"
OUTPUT_ROOT = "059-Tsukihime-tree"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compile Tsukihime story graph to JSON + EPUB")
    parser.add_argument(
        "--no-import",
        action="store_true",
        help="Skip re-parsing 0.txt and load directly from SQLite",
    )
    parser.add_argument(
        "--script",
        type=Path,
        default=import_tsukihime_graph.DEFAULT_SCRIPT_PATH,
        help="Path to Tsukihime 0.txt",
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite DB path (default: {DEFAULT_DB_PATH})",
    )
    parser.add_argument(
        "--epub",
        type=Path,
        default=DEFAULT_EPUB_PATH,
        help=f"Output EPUB path (default: {DEFAULT_EPUB_PATH})",
    )
    args = parser.parse_args(argv)

    if not args.no_import:
        db_stats = import_tsukihime_graph.import_to_db(args.script, args.db)
        print(
            f"[import] book={db_stats['book_id']} nodes={db_stats['node_count']} "
            f"edges={db_stats['edge_count']} chars={db_stats['total_chars']} "
            f"db_bytes={args.db.stat().st_size}"
        )

    db = StoryGraphDB(args.db)
    book = db.load_book(import_tsukihime_graph.BOOK_ID)
    records, report = graph_compile.compile_book(book)

    print("[compile]", json.dumps(report, ensure_ascii=False))

    json_path = emit.write_book(
        root=OUTPUT_ROOT,
        records=records,
        file=f"story_graph:{book['book_id']}",
        codec="utf-8",
        tag="熟肉",
        title=book.get("title") or "月姬（树状合订本）",
        engine=book.get("engine") or "nscripter",
        note="Compiled from StoryGraphDB via graph_compile.py",
        cover=report.get("cover") or None,
    )
    print(f"[json] wrote {json_path}")

    body, status = emit.normalise(records)
    args.epub.parent.mkdir(parents=True, exist_ok=True)
    make_epub.build(
        body + status,
        args.epub,
        title=book.get("title") or "月姬（树状合订本）",
        cover=report.get("cover") or None,
    )
    print(f"[epub] wrote {args.epub} ({args.epub.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
