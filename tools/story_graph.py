#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Generic SQLite directed-multigraph store for visual novel story scripts.

Stores book metadata, compressed per-node dialogue/narration records, and
ordered multigraph edges (allowing parallel edges between the same pair of
nodes with distinct choices, conditions, or state effects).
"""
from __future__ import annotations

import argparse
import json
import random
import sqlite3
import sys
import time
import zlib
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, TypeVar

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "story_graphs.sqlite"
VALID_NODE_TYPES = ("scene", "hub", "end_true", "end_good", "end_bad")

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS books (
    book_id TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '',
    engine TEXT NOT NULL DEFAULT '',
    entry_node TEXT NOT NULL DEFAULT '',
    config_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS nodes (
    book_id TEXT NOT NULL,
    node_id TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    node_type TEXT NOT NULL DEFAULT 'scene'
        CHECK (node_type IN ('scene', 'hub', 'end_true', 'end_good', 'end_bad')),
    char_count INTEGER NOT NULL DEFAULT 0,
    record_count INTEGER NOT NULL DEFAULT 0,
    payload_zlib BLOB NOT NULL,
    PRIMARY KEY (book_id, node_id),
    FOREIGN KEY (book_id) REFERENCES books(book_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS edges (
    edge_id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id TEXT NOT NULL,
    src_node TEXT NOT NULL,
    dst_node TEXT NOT NULL,
    order_idx INTEGER NOT NULL DEFAULT 0,
    edge_type TEXT NOT NULL DEFAULT 'choice',
    choice_text TEXT NOT NULL DEFAULT '',
    condition TEXT NOT NULL DEFAULT '',
    effects_json TEXT NOT NULL DEFAULT '{}',
    is_dead_end INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (book_id) REFERENCES books(book_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_edges_src ON edges(book_id, src_node);
CREATE INDEX IF NOT EXISTS idx_edges_dst ON edges(book_id, dst_node);

CREATE TABLE IF NOT EXISTS assets (
    book_id TEXT NOT NULL,
    asset_id TEXT NOT NULL,
    group_id TEXT NOT NULL,
    variant_idx INTEGER NOT NULL DEFAULT 0,
    rel_path TEXT NOT NULL,
    mime TEXT NOT NULL DEFAULT 'image/jpeg',
    width INTEGER NOT NULL DEFAULT 0,
    height INTEGER NOT NULL DEFAULT 0,
    caption TEXT NOT NULL DEFAULT '',
    is_cover INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (book_id, asset_id),
    FOREIGN KEY (book_id) REFERENCES books(book_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_assets_group ON assets(book_id, group_id, variant_idx);

CREATE TABLE IF NOT EXISTS branch_judgments (
    book_id TEXT NOT NULL,
    node_a TEXT NOT NULL,
    node_b TEXT NOT NULL,
    line_sim REAL NOT NULL DEFAULT 0.0,
    char_sim REAL NOT NULL DEFAULT 0.0,
    same_source INTEGER NOT NULL DEFAULT 0,
    merge_mode TEXT NOT NULL DEFAULT 'keep_separate',
    model TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (book_id, node_a, node_b),
    FOREIGN KEY (book_id) REFERENCES books(book_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS diff_hunk_judgments (
    book_id TEXT NOT NULL,
    base_node TEXT NOT NULL,
    var_node TEXT NOT NULL,
    hunk_hash TEXT NOT NULL,
    same_meaning INTEGER NOT NULL,
    model TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (book_id, base_node, var_node, hunk_hash),
    FOREIGN KEY (book_id) REFERENCES books(book_id) ON DELETE CASCADE
);
"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _compress_records(records: list[dict[str, Any]]) -> bytes:
    raw = json.dumps(records, ensure_ascii=False).encode("utf-8")
    return zlib.compress(raw, level=6)


def _decompress_records(blob: bytes) -> list[dict[str, Any]]:
    if not blob:
        return []
    return json.loads(zlib.decompress(blob).decode("utf-8"))


def _compute_counts(records: list[dict[str, Any]]) -> tuple[int, int]:
    text_kinds = {"speech", "narration", "choice", "text"}
    chars = sum(
        len((r.get("text") or "").strip())
        for r in records
        if r.get("kind", "text") in text_kinds
    )
    return chars, len(records)


_T = TypeVar("_T")


def _is_lock_error(exc: sqlite3.OperationalError) -> bool:
    msg = str(exc).lower()
    return "locked" in msg or "busy" in msg


def _run_with_lock_retry(
    fn: Callable[[], _T],
    max_retries: int = 12,
    base_delay: float = 0.1,
    max_delay: float = 30.0,
) -> _T:
    """Retry database operations on transient SQLite locked/busy errors."""
    for attempt in range(max_retries + 1):
        try:
            return fn()
        except sqlite3.OperationalError as exc:
            if attempt >= max_retries or not _is_lock_error(exc):
                raise
            delay = min(max_delay, base_delay * (2 ** attempt)) * random.uniform(0.5, 1.5)
            time.sleep(min(max_delay, delay))
    raise RuntimeError("Unreachable retry loop exit")


class StoryGraphDB:
    """SQLite-backed directed multigraph store for story scripts."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else DEFAULT_DB_PATH

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=60.0)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout = 60000;")
            try:
                cur_mode = conn.execute("PRAGMA journal_mode;").fetchone()
                if not cur_mode or str(cur_mode[0]).lower() != "wal":
                    conn.execute("PRAGMA journal_mode = WAL;")
            except sqlite3.OperationalError:
                # Safe fallback on read-only DBs or transient WAL-switch contention
                pass
            conn.execute("PRAGMA foreign_keys = ON;")
            with conn:
                yield conn
        finally:
            conn.close()

    def init_schema(self) -> None:
        """Create tables and indexes if they do not exist."""
        def _do() -> None:
            with self._connect() as conn:
                conn.executescript(SCHEMA_SQL)

        _run_with_lock_retry(_do)

    def replace_book(
        self,
        book_id: str,
        title: str = "",
        engine: str = "",
        entry_node: str = "",
        config: dict[str, Any] | str | None = None,
        nodes: list[dict[str, Any]] | dict[str, dict[str, Any]] | None = None,
        edges: list[dict[str, Any]] | None = None,
        assets: list[dict[str, Any]] | None = None,
    ) -> None:
        """Atomically replace a book and all of its nodes, edges, and assets."""
        self.init_schema()
        if isinstance(config, str):
            config_json = config
        else:
            config_json = json.dumps(config or {}, ensure_ascii=False)

        if isinstance(nodes, dict):
            node_items = [
                {"node_id": nid, **ndata} for nid, ndata in nodes.items()
            ]
        else:
            node_items = list(nodes or [])

        node_rows = []
        for n in node_items:
            nid = str(n["node_id"])
            ntype = n.get("node_type") or "scene"
            if ntype not in VALID_NODE_TYPES:
                raise ValueError(f"Invalid node_type {ntype!r} for node {nid!r}")
            records = list(n.get("records") or [])
            auto_chars, auto_recs = _compute_counts(records)
            char_count = int(n["char_count"]) if n.get("char_count") is not None else auto_chars
            record_count = int(n["record_count"]) if n.get("record_count") is not None else auto_recs
            payload_zlib = n.get("payload_zlib")
            if payload_zlib is None:
                payload_zlib = _compress_records(records)
            node_rows.append((
                book_id,
                nid,
                str(n.get("title") or ""),
                ntype,
                char_count,
                record_count,
                payload_zlib,
            ))

        edge_rows = []
        for idx, e in enumerate(edges or []):
            effects = e.get("effects")
            if "effects_json" in e and e["effects_json"] is not None:
                effects_json = (
                    e["effects_json"]
                    if isinstance(e["effects_json"], str)
                    else json.dumps(e["effects_json"], ensure_ascii=False)
                )
            else:
                effects_json = json.dumps(effects or {}, ensure_ascii=False)
            edge_rows.append((
                book_id,
                str(e["src_node"]),
                str(e["dst_node"]),
                int(e.get("order_idx", idx)),
                str(e.get("edge_type") or "choice"),
                str(e.get("choice_text") or ""),
                str(e.get("condition") or ""),
                effects_json,
                1 if e.get("is_dead_end") else 0,
            ))

        asset_rows = []
        for a in assets or []:
            aid = str(a["asset_id"])
            asset_rows.append((
                book_id,
                aid,
                str(a.get("group_id") or aid),
                int(a.get("variant_idx", 0)),
                str(a["rel_path"]),
                str(a.get("mime") or "image/jpeg"),
                int(a.get("width") or 0),
                int(a.get("height") or 0),
                str(a.get("caption") or ""),
                1 if a.get("is_cover") else 0,
            ))

        valid_node_ids = {r[1] for r in node_rows}

        now = _utc_now()

        def _do_replace() -> None:
            self.init_schema()
            with self._connect() as conn:
                conn.execute("BEGIN IMMEDIATE;")
                # Preserve cached branch_judgments whose endpoints still exist in the new graph
                preserved_judgments = [
                    (
                        r["book_id"],
                        r["node_a"],
                        r["node_b"],
                        r["line_sim"],
                        r["char_sim"],
                        r["same_source"],
                        r["merge_mode"],
                        r["model"],
                        r["reason"],
                        r["updated_at"],
                    )
                    for r in conn.execute(
                        """
                        SELECT book_id, node_a, node_b, line_sim, char_sim,
                               same_source, merge_mode, model, reason, updated_at
                        FROM branch_judgments
                        WHERE book_id = ?
                        """,
                        (book_id,),
                    ).fetchall()
                    if r["node_a"] in valid_node_ids and r["node_b"] in valid_node_ids
                ]
                preserved_hunk_judgments = [
                    (
                        r["book_id"],
                        r["base_node"],
                        r["var_node"],
                        r["hunk_hash"],
                        r["same_meaning"],
                        r["model"],
                        r["updated_at"],
                    )
                    for r in conn.execute(
                        """
                        SELECT book_id, base_node, var_node, hunk_hash,
                               same_meaning, model, updated_at
                        FROM diff_hunk_judgments
                        WHERE book_id = ?
                        """,
                        (book_id,),
                    ).fetchall()
                    if r["base_node"] in valid_node_ids and r["var_node"] in valid_node_ids
                ]

                conn.execute("DELETE FROM books WHERE book_id = ?", (book_id,))
                conn.execute(
                    """
                    INSERT INTO books (book_id, title, engine, entry_node, config_json, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (book_id, title, engine, entry_node, config_json, now),
                )
                conn.executemany(
                    """
                    INSERT INTO nodes (
                        book_id, node_id, title, node_type, char_count, record_count, payload_zlib
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    node_rows,
                )
                conn.executemany(
                    """
                    INSERT INTO edges (
                        book_id, src_node, dst_node, order_idx, edge_type,
                        choice_text, condition, effects_json, is_dead_end
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    edge_rows,
                )
                if asset_rows:
                    conn.executemany(
                        """
                        INSERT INTO assets (
                            book_id, asset_id, group_id, variant_idx, rel_path,
                            mime, width, height, caption, is_cover
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        asset_rows,
                    )
                if preserved_judgments:
                    conn.executemany(
                        """
                        INSERT INTO branch_judgments (
                            book_id, node_a, node_b, line_sim, char_sim,
                            same_source, merge_mode, model, reason, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        preserved_judgments,
                    )
                if preserved_hunk_judgments:
                    conn.executemany(
                        """
                        INSERT INTO diff_hunk_judgments (
                            book_id, base_node, var_node, hunk_hash,
                            same_meaning, model, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        preserved_hunk_judgments,
                    )

        _run_with_lock_retry(_do_replace)

    def load_book(self, book_id: str) -> dict[str, Any]:
        """Load a complete book (metadata, decompressed nodes, and ordered edges)."""
        self.init_schema()
        with self._connect() as conn:
            book_row = conn.execute(
                "SELECT * FROM books WHERE book_id = ?", (book_id,)
            ).fetchone()
            if book_row is None:
                raise KeyError(f"Book not found: {book_id}")

            node_rows = conn.execute(
                "SELECT * FROM nodes WHERE book_id = ? ORDER BY node_id",
                (book_id,),
            ).fetchall()
            edge_rows = conn.execute(
                "SELECT * FROM edges WHERE book_id = ? ORDER BY src_node, order_idx, edge_id",
                (book_id,),
            ).fetchall()
            asset_rows = conn.execute(
                "SELECT * FROM assets WHERE book_id = ? ORDER BY is_cover DESC, group_id, variant_idx, asset_id",
                (book_id,),
            ).fetchall()

        nodes: dict[str, dict[str, Any]] = {}
        for r in node_rows:
            nodes[r["node_id"]] = {
                "node_id": r["node_id"],
                "title": r["title"],
                "node_type": r["node_type"],
                "char_count": r["char_count"],
                "record_count": r["record_count"],
                "records": _decompress_records(r["payload_zlib"]),
            }

        edges: list[dict[str, Any]] = []
        for r in edge_rows:
            try:
                effects = json.loads(r["effects_json"]) if r["effects_json"] else {}
            except json.JSONDecodeError:
                effects = {}
            edges.append({
                "edge_id": r["edge_id"],
                "src_node": r["src_node"],
                "dst_node": r["dst_node"],
                "order_idx": r["order_idx"],
                "edge_type": r["edge_type"],
                "choice_text": r["choice_text"],
                "condition": r["condition"],
                "effects": effects,
                "effects_json": r["effects_json"],
                "is_dead_end": bool(r["is_dead_end"]),
            })

        assets: list[dict[str, Any]] = []
        for r in asset_rows:
            assets.append({
                "asset_id": r["asset_id"],
                "group_id": r["group_id"],
                "variant_idx": r["variant_idx"],
                "rel_path": r["rel_path"],
                "mime": r["mime"],
                "width": r["width"],
                "height": r["height"],
                "caption": r["caption"],
                "is_cover": bool(r["is_cover"]),
            })

        try:
            config = json.loads(book_row["config_json"]) if book_row["config_json"] else {}
        except json.JSONDecodeError:
            config = {}

        return {
            "book_id": book_row["book_id"],
            "title": book_row["title"],
            "engine": book_row["engine"],
            "entry_node": book_row["entry_node"],
            "config": config,
            "updated_at": book_row["updated_at"],
            "nodes": nodes,
            "edges": edges,
            "assets": assets,
        }

    def list_books(self) -> list[dict[str, Any]]:
        """List all stored books with node and edge counts."""
        self.init_schema()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    b.book_id, b.title, b.engine, b.entry_node, b.updated_at,
                    COALESCE(n.node_count, 0) AS node_count,
                    COALESCE(n.total_chars, 0) AS total_chars,
                    COALESCE(n.total_records, 0) AS total_records,
                    COALESCE(e.edge_count, 0) AS edge_count,
                    COALESCE(a.asset_count, 0) AS asset_count,
                    COALESCE(a.cover_count, 0) AS cover_count
                FROM books b
                LEFT JOIN (
                    SELECT book_id, COUNT(*) AS node_count,
                           SUM(char_count) AS total_chars,
                           SUM(record_count) AS total_records
                    FROM nodes GROUP BY book_id
                ) n ON b.book_id = n.book_id
                LEFT JOIN (
                    SELECT book_id, COUNT(*) AS edge_count
                    FROM edges GROUP BY book_id
                ) e ON b.book_id = e.book_id
                LEFT JOIN (
                    SELECT book_id, COUNT(*) AS asset_count,
                           COALESCE(SUM(CASE WHEN is_cover = 1 THEN 1 ELSE 0 END), 0) AS cover_count
                    FROM assets GROUP BY book_id
                ) a ON b.book_id = a.book_id
                ORDER BY b.book_id
                """
            ).fetchall()
        return [dict(r) for r in rows]

    def get_stats(self, book_id: str | None = None) -> dict[str, Any]:
        """Return aggregate statistics for one book or the whole database."""
        self.init_schema()
        with self._connect() as conn:
            if book_id is not None:
                book = conn.execute(
                    "SELECT * FROM books WHERE book_id = ?", (book_id,)
                ).fetchone()
                if book is None:
                    raise KeyError(f"Book not found: {book_id}")
                type_rows = conn.execute(
                    """
                    SELECT node_type, COUNT(*) AS cnt,
                           SUM(char_count) AS chars,
                           SUM(record_count) AS records
                    FROM nodes WHERE book_id = ?
                    GROUP BY node_type
                    """,
                    (book_id,),
                ).fetchall()
                edge_stats = conn.execute(
                    """
                    SELECT COUNT(*) AS total_edges,
                           SUM(CASE WHEN is_dead_end = 1 THEN 1 ELSE 0 END) AS dead_end_edges
                    FROM edges WHERE book_id = ?
                    """,
                    (book_id,),
                ).fetchone()
                parallel_pairs = conn.execute(
                    """
                    SELECT COUNT(*) AS cnt FROM (
                        SELECT src_node, dst_node FROM edges
                        WHERE book_id = ?
                        GROUP BY src_node, dst_node
                        HAVING COUNT(*) > 1
                    )
                    """,
                    (book_id,),
                ).fetchone()
                asset_stats = conn.execute(
                    """
                    SELECT COUNT(*) AS asset_count,
                           COALESCE(SUM(CASE WHEN is_cover = 1 THEN 1 ELSE 0 END), 0) AS cover_count
                    FROM assets WHERE book_id = ?
                    """,
                    (book_id,),
                ).fetchone()
                by_type = {
                    r["node_type"]: {
                        "count": r["cnt"],
                        "chars": r["chars"] or 0,
                        "records": r["records"] or 0,
                    }
                    for r in type_rows
                }
                return {
                    "book_id": book["book_id"],
                    "title": book["title"],
                    "engine": book["engine"],
                    "entry_node": book["entry_node"],
                    "updated_at": book["updated_at"],
                    "node_count": sum(v["count"] for v in by_type.values()),
                    "total_chars": sum(v["chars"] for v in by_type.values()),
                    "total_records": sum(v["records"] for v in by_type.values()),
                    "edge_count": edge_stats["total_edges"] or 0,
                    "dead_end_edges": edge_stats["dead_end_edges"] or 0,
                    "parallel_edge_pairs": parallel_pairs["cnt"] or 0,
                    "asset_count": asset_stats["asset_count"] or 0,
                    "cover_count": asset_stats["cover_count"] or 0,
                    "node_types": by_type,
                }

            books = self.list_books()
            return {
                "db_path": str(self.db_path),
                "book_count": len(books),
                "total_nodes": sum(b["node_count"] for b in books),
                "total_edges": sum(b["edge_count"] for b in books),
                "total_chars": sum(b["total_chars"] for b in books),
                "total_records": sum(b["total_records"] for b in books),
                "asset_count": sum(b["asset_count"] for b in books),
                "cover_count": sum(b["cover_count"] for b in books),
                "books": books,
            }

    def has_book(self, book_id: str) -> bool:
        """Return True if `book_id` exists in the `books` table."""
        self.init_schema()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM books WHERE book_id = ?", (book_id,)
            ).fetchone()
            return row is not None

    def load_branch_judgments(self, book_id: str) -> dict[tuple[str, str], dict[str, Any]]:
        """Load cached LLM/heuristic branch judgments for `book_id` keyed by (node_a, node_b)."""
        self.init_schema()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT node_a, node_b, line_sim, char_sim, same_source,
                       merge_mode, model, reason, updated_at
                FROM branch_judgments
                WHERE book_id = ?
                """,
                (book_id,),
            ).fetchall()
        out: dict[tuple[str, str], dict[str, Any]] = {}
        for r in rows:
            a, b = str(r["node_a"]), str(r["node_b"])
            key = (a, b) if a <= b else (b, a)
            out[key] = {
                "node_a": key[0],
                "node_b": key[1],
                "line_sim": float(r["line_sim"]),
                "char_sim": float(r["char_sim"]),
                "same_source": bool(r["same_source"]),
                "merge_mode": str(r["merge_mode"]),
                "model": str(r["model"]),
                "reason": str(r["reason"]),
                "updated_at": str(r["updated_at"]),
            }
        return out

    def upsert_branch_judgments(
        self, book_id: str, items: list[dict[str, Any]]
    ) -> int:
        """Upsert cached branch judgment records (normalizing node_a < node_b)."""
        if not items:
            return 0
        self.init_schema()
        now = _utc_now()
        rows = []
        for it in items:
            u = str(it["node_a"])
            v = str(it["node_b"])
            if u == v:
                continue
            a, b = (u, v) if u < v else (v, u)
            rows.append((
                book_id,
                a,
                b,
                float(it.get("line_sim", 0.0)),
                float(it.get("char_sim", 0.0)),
                1 if it.get("same_source") else 0,
                str(it.get("merge_mode") or "keep_separate"),
                str(it.get("model") or ""),
                str(it.get("reason") or ""),
                str(it.get("updated_at") or now),
            ))
        if not rows:
            return 0

        def _do_upsert() -> None:
            with self._connect() as conn:
                conn.execute("BEGIN IMMEDIATE;")
                conn.executemany(
                    """
                    INSERT INTO branch_judgments (
                        book_id, node_a, node_b, line_sim, char_sim,
                        same_source, merge_mode, model, reason, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(book_id, node_a, node_b) DO UPDATE SET
                        line_sim = excluded.line_sim,
                        char_sim = excluded.char_sim,
                        same_source = excluded.same_source,
                        merge_mode = excluded.merge_mode,
                        model = excluded.model,
                        reason = excluded.reason,
                        updated_at = excluded.updated_at
                    """,
                    rows,
                )

        _run_with_lock_retry(_do_upsert)
        return len(rows)

    def load_diff_hunk_judgments(
        self, book_id: str
    ) -> dict[tuple[str, str, str], dict[str, Any]]:
        """Load cached diff-hunk synonym judgments keyed by (base_node, var_node, hunk_hash)."""
        self.init_schema()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT base_node, var_node, hunk_hash, same_meaning, model, updated_at
                FROM diff_hunk_judgments
                WHERE book_id = ?
                """,
                (book_id,),
            ).fetchall()
        out: dict[tuple[str, str, str], dict[str, Any]] = {}
        for r in rows:
            key = (str(r["base_node"]), str(r["var_node"]), str(r["hunk_hash"]))
            out[key] = {
                "base_node": key[0],
                "var_node": key[1],
                "hunk_hash": key[2],
                "same_meaning": bool(r["same_meaning"]),
                "model": str(r["model"]),
                "updated_at": str(r["updated_at"]),
            }
        return out

    def upsert_diff_hunk_judgments(
        self, book_id: str, rows: list[dict[str, Any]]
    ) -> int:
        """Upsert cached diff-hunk synonym judgment records."""
        if not rows:
            return 0
        self.init_schema()
        now = _utc_now()
        payload_rows = []
        for it in rows:
            base_node = str(it["base_node"])
            var_node = str(it["var_node"])
            hunk_hash = str(it["hunk_hash"])
            if not base_node or not var_node or not hunk_hash:
                continue
            payload_rows.append((
                book_id,
                base_node,
                var_node,
                hunk_hash,
                1 if it.get("same_meaning") else 0,
                str(it.get("model") or ""),
                str(it.get("updated_at") or now),
            ))
        if not payload_rows:
            return 0

        def _do_upsert_hunks() -> None:
            with self._connect() as conn:
                conn.execute("BEGIN IMMEDIATE;")
                conn.executemany(
                    """
                    INSERT INTO diff_hunk_judgments (
                        book_id, base_node, var_node, hunk_hash,
                        same_meaning, model, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(book_id, base_node, var_node, hunk_hash) DO UPDATE SET
                        same_meaning = excluded.same_meaning,
                        model = excluded.model,
                        updated_at = excluded.updated_at
                    """,
                    payload_rows,
                )

        _run_with_lock_retry(_do_upsert_hunks)
        return len(payload_rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Story graph SQLite store CLI")
    parser.add_argument(
        "--db",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"Path to SQLite DB (default: {DEFAULT_DB_PATH})",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_stats = sub.add_parser("stats", help="Show database or book stats")
    p_stats.add_argument("book_id", nargs="?", help="Optional book_id")

    sub.add_parser("list", help="List stored books")

    args = parser.parse_args(argv)
    db = StoryGraphDB(args.db)

    if args.cmd == "list":
        books = db.list_books()
        if not books:
            print("(no books in database)")
            return 0
        for b in books:
            print(
                f"{b['book_id']}  {b['title']}  [{b['engine']}]  "
                f"nodes={b['node_count']}  edges={b['edge_count']}  chars={b['total_chars']}"
            )
        return 0

    if args.cmd == "stats":
        try:
            st = db.get_stats(args.book_id)
        except KeyError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        print(json.dumps(st, ensure_ascii=False, indent=2))
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
