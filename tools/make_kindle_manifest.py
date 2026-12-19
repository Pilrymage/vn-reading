#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Build the "push to Kindle" manifest: one best edition per 熟肉 title.

Selection rule (revised 2026-12-12)
-----------------------------------
**Newest published edition wins.** The old rule preferred `-tree` stem suffixes,
which meant a freshly compiled `-walkthrough` book could never reach the device
as long as a tree edition existed. The rule is now:

    pick = newest build; within one publish batch prefer the structured edition

* route slices (`-arcueid-true`, `-al`, …) are still never the title's full text;
* "build time" is the EPUB's own `dcterms:modified` (falling back to file mtime),
  so a copied file keeps its real age and a re-emitted one jumps ahead;
* editions built within `BATCH_WINDOW` of each other count as the same batch —
  Calibre writes flat and `-tree` variants seconds apart, and ordering them by
  seconds would silently demote 47 titles to their flat editions. Inside a batch
  the structured edition (`-tree` / `-story`) wins, then the larger file.

Candidates come from two places, because a new edition is often compiled to
`out/` first and published to the Calibre library later:

* `F:/Galgame/Calibre/**` — files whose parent folder starts with the row
  number (`059-Tsukihime-tree/`);
* `out/*.epub` — a file is admitted only when `data/nitro_records/<stem>.json`
  exists and resolves to this row (`file: story_graph:059-Tsukihime`, or the
  numeric prefix of the record stem for pre-graph records).

`story_graphs.sqlite` is consulted for each work's `books.updated_at` (the time
its graph was last written) and reported per row, so a stale artifact is
visible: when a row's newest compile record is newer than the chosen EPUB the
run prints it under 「记录比成品新」. The DB has one row per *work*, not per
edition, so it cannot rank editions by itself — the artifact's own build time
does that job.

Output: `data/kindle_manifest.json` + a printable table, a change list against
the previous manifest, and warnings for missing / stale rows.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
RECORDS = DATA / "nitro_records"
OUT = ROOT / "out"
DB = DATA / "story_graphs.sqlite"
LIBRARY = Path("F:/Galgame/Calibre")

# Variant suffixes that are slices of one title rather than the title itself.
SLICE = ("-al", "-le", "-ru", "-arcueid-true", "-akiha-true", "-ciel-true",
         "-hisui-true", "-kohaku-true")

# Junk that happens to sit in out/ (old smoke tests, reference dumps).
SKIP_STEMS = ("test-", "_")

# Editions built within this many seconds are one publish batch: Calibre writes
# the flat and `-tree` variants of a title seconds apart, and ranking those by
# seconds alone would demote every structured edition to its flat twin.
BATCH_WINDOW = 600


def local(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M")


def record_book_id(path: Path) -> str | None:
    """`story_graph:059-Tsukihime` -> `059-Tsukihime`; None for non-graph records."""
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    f = (d.get("file") or "").strip()
    if f.startswith("story_graph:"):
        return f.split(":", 1)[1].strip() or None
    return None


def row_of_book_id(book_id: str) -> int | None:
    head = book_id.split("-", 1)[0]
    return int(head) if head.isdigit() else None


def row_of_record(path: Path) -> int | None:
    """Row for a record file: graph id first, else the numeric stem prefix."""
    bid = record_book_id(path)
    if bid:
        row = row_of_book_id(bid)
        if row is not None:
            return row
    head = path.stem.split("-", 1)[0]
    return int(head) if head.isdigit() else None


def graph_times() -> dict[int, str]:
    """row -> newest `books.updated_at` for that work, as local time.

    The DB keeps one row per *work*, written when its graph is imported, so this
    is "when the graph last changed", not a per-edition compile stamp.
    """
    if not DB.exists():
        return {}
    out: dict[int, str] = {}
    rows: list[tuple[str, str]] = []
    con = None
    try:
        con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
        rows = con.execute("select book_id, updated_at from books").fetchall()
    except sqlite3.Error as exc:
        print(f"  [warn] 读不到 {DB.name}: {exc}")
        return {}
    finally:
        if con is not None:
            con.close()
    for bid, updated in rows:
        row = row_of_book_id(bid)
        if row is None or not updated:
            continue
        try:
            stamp = datetime.fromisoformat(updated.replace("Z", "+00:00")).timestamp()
        except ValueError:
            continue
        text = local(stamp)
        if row not in out or text > out[row]:
            out[row] = text
    return out


def sha256(p: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for block in iter(lambda: fh.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def usable_epub(p: Path) -> bool:
    """Cheap sanity gate: a real zip that still carries the EPUB mimetype."""
    try:
        if p.stat().st_size < 1024:
            return False
        with zipfile.ZipFile(p) as z:
            return "mimetype" in z.namelist()
    except (OSError, zipfile.BadZipFile):
        return False


def candidates_for(row: int, out_index: dict[int, list[Path]]) -> list[tuple[Path, str]]:
    prefix = f"{row:03d}-" if row < 1000 else f"{row}-"
    found: dict[Path, str] = {}
    if LIBRARY.exists():
        for p in LIBRARY.rglob("*.epub"):
            if p.parent.name.startswith(prefix):
                found[p.resolve()] = "library"
    for p in out_index.get(row, []):
        found.setdefault(p.resolve(), "out")
    return [(p, src) for p, src in found.items()]


def build_time(p: Path) -> float:
    """When this EPUB was actually built: `dcterms:modified`, else file mtime."""
    try:
        with zipfile.ZipFile(p) as z:
            opf = next((n for n in z.namelist() if n.endswith(".opf")), None)
            if opf:
                text = z.read(opf).decode("utf-8", "replace")
                m = re.search(r'<meta property="dcterms:modified"[^>]*>([^<]+)</meta>', text)
                if m:
                    return datetime.fromisoformat(m.group(1).replace("Z", "+00:00")).timestamp()
    except (OSError, zipfile.BadZipFile, ValueError):
        pass
    return p.stat().st_mtime


# Suffixes that name the *edition* of a work rather than a different work.
VARIANT_SUFFIXES = ("walkthrough", "tree", "story", "named", "fixed")

# Inside one compile batch the walkthrough edition is the one to read: it is the
# full guided route with every branch in reading order. A tree edition hangs the
# same graph on a chapter outline; a flat edition is the raw dump.
MODE_PRIORITY = {"walkthrough": 0, "tree": 1, "story": 1, "named": 2, "fixed": 2,
                 "flat": 3, "slice": 9}


def variant_of(stem: str) -> str:
    """Edition kind of a record or EPUB stem: walkthrough / tree / flat / slice."""
    base = re.sub(r"^\d+-", "", stem)
    for suffix in VARIANT_SUFFIXES:
        if base.endswith("-" + suffix):
            return suffix
    if any(stem.endswith(s) for s in SLICE):
        return "slice"
    return "flat"


def source_time(p: Path, row: int,
                rec_times: dict[tuple[int, str], float]) -> tuple[float, str]:
    """When this edition was compiled: its source record's mtime.

    The EPUB's own dcterms:modified is not that. Republishing the whole Calibre
    library (publish.py) restamps every file at once, which would make a re-emit
    of an eight-day-old record look newer than a fresh compile -- measured on
    2026-12-13: 060-Kagetsu Tohya-tree.epub carries a 12-13 stamp but was built
    from a 12-08 record, and the 12-12 walkthrough compile of the same work is
    the newer text. The record is what the compile wrote, so its mtime is the
    real compile time; the build stamp is the fallback for an EPUB with no
    record behind it.
    """
    rec = rec_times.get((row, variant_of(p.stem)))
    if rec:
        return rec, "record"
    return build_time(p), "build"


def pick_best(cands: list[tuple[Path, str]], row: int,
              rec_times: dict[tuple[int, str], float]) -> tuple[Path, str] | None:
    """Newest compile wins; editions of one batch fall back to the best mode."""
    live = [c for c in cands if variant_of(c[0].stem) != "slice"]
    if not live:
        return None
    timed = [(source_time(p, row, rec_times)[0], p, src) for p, src in live]
    newest = max(t[0] for t in timed)
    batch = [t for t in timed if newest - t[0] <= BATCH_WINDOW]
    batch.sort(key=lambda t: (MODE_PRIORITY.get(variant_of(t[1].stem), 9),
                              -t[1].stat().st_size, -t[0]))
    return batch[0][1], batch[0][2]


def main() -> int:
    audit = json.loads((DATA / "中文审计.json").read_text(encoding="utf-8"))
    table = json.loads((DATA / "进度总表.json").read_text(encoding="utf-8"))
    by_row = {r["row"]: r for r in table}
    graphs = graph_times()

    # row -> best audit record (unchanged: text stats come from the audit)
    best: dict[int, dict] = {}
    for a in audit:
        if a["tag"] != "熟肉":
            continue
        head = a["file"].split("-", 1)[0]
        row = int(head) if head.isdigit() else -1
        if row < 0:
            continue
        rank_ = (0 if a.get("structure") not in (None, "", "平铺") else 1, -a["chars"])
        cur = best.get(row)
        if cur is None or rank_ < cur["_rank"]:
            best[row] = {**a, "_rank": rank_, "row": row}

    # out/*.epub admitted only when a record ties the file to a row
    out_index: dict[int, list[Path]] = {}
    record_mtime: dict[str, float] = {}      # stem -> newest record mtime
    row_record_mtime: dict[int, float] = {}  # row  -> newest record mtime
    rec_times: dict[tuple[int, str], float] = {}  # (row, variant) -> compile time
    for rec in RECORDS.glob("*.json"):
        row = row_of_record(rec)
        if row is None:
            continue
        mtime = rec.stat().st_mtime
        record_mtime[rec.stem] = max(record_mtime.get(rec.stem, 0.0), mtime)
        row_record_mtime[row] = max(row_record_mtime.get(row, 0.0), mtime)
        key = (row, variant_of(rec.stem))
        rec_times[key] = max(rec_times.get(key, 0.0), mtime)
        if rec.stem.startswith(SKIP_STEMS):
            continue
        epub = OUT / f"{rec.stem}.epub"
        if epub.exists() and usable_epub(epub):
            out_index.setdefault(row, []).append(epub)

    entries, missing, stale, unpublished = [], [], [], []
    for row, a in sorted(best.items()):
        meta = by_row.get(row, {})
        folder = meta.get("folder") or ""
        cands = candidates_for(row, out_index)
        chosen = pick_best(cands, row, rec_times)
        if chosen is None:
            missing.append((row, meta.get("title_en") or a["root"], folder))
            continue
        pick, source = chosen
        st = pick.stat()
        built = build_time(pick)
        compiled, basis = source_time(pick, row, rec_times)
        own = record_mtime.get(pick.stem, 0.0)
        if own > built + 60:
            # the chosen file was built before its own record: rebuild & re-push
            stale.append((row, pick.name, local(built), local(own)))
        elif row_record_mtime.get(row, 0.0) > compiled + BATCH_WINDOW:
            # another edition of this work was compiled later but never emitted
            unpublished.append((row, pick.name, local(row_record_mtime[row])))
        entries.append({
            "row": row,
            "title": meta.get("title_en") or a["root"],
            "category": folder or "未分类",
            "dialogue_chars": a["chars"],
            "structure": a.get("structure") or "平铺",
            "stem": pick.stem,
            "variant": variant_of(pick.stem),
            "source": source,
            "compiled_at": local(compiled) if basis == "record" else "",
            "time_basis": basis,
            "built_at": local(built),
            "graph_updated_at": graphs.get(row, ""),
            "path": str(pick),
            "name": pick.name,
            "bytes": st.st_size,
            "sha256": sha256(pick),
        })

    out_path = DATA / "kindle_manifest.json"
    prev: dict[int, str] = {}
    if out_path.exists():
        try:
            for e in json.loads(out_path.read_text(encoding="utf-8")):
                prev[e["row"]] = e["name"]
        except ValueError:
            prev = {}

    out_path.write_text(json.dumps(entries, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"{'行':>6} {'分类':<10} {'字数':>10}  {'来源':<8} {'编译':<16} {'版本':<12} 文件")
    for e in entries:
        when = e['compiled_at'] or e['built_at']
        print(f"{e['row']:>6} {e['category']:<10} {e['dialogue_chars']:>10,}  "
              f"{e['source']:<8} {when:<16} {e['variant']:<12} {e['name']}")
    total = sum(e["bytes"] for e in entries)
    print(f"\n共 {len(entries)} 本，{total/1048576:.1f} MiB -> {out_path}")

    changed = [(e["row"], prev.get(e["row"], "(新)"), e["name"]) for e in entries
               if prev.get(e["row"]) != e["name"]]
    if changed:
        print(f"\n与上一版清单相比换了 {len(changed)} 行：")
        for row, old, new in changed:
            print(f"  {row:>6}  {old}  ->  {new}")
    else:
        print("\n与上一版清单相同（无行变化）")

    if stale:
        print(f"\n记录比成品新（{len(stale)} 行，选的这本 EPUB 落后于它自己的编译记录）：")
        for row, name, built, rec in stale:
            print(f"  {row:>6}  {name:<40} epub {built} / record {rec}")
    if unpublished:
        print(f"\n另有更晚编译但没出书（{len(unpublished)} 行）：")
        for row, name, rec in unpublished:
            print(f"  {row:>6}  {name:<40} 最新记录 {rec}")
    if missing:
        print(f"\n缺书 {len(missing)}：")
        for row, title, folder in missing:
            print(f"  {row}  {title}  ({folder})")
    by_cat: dict[str, list] = {}
    for e in entries:
        by_cat.setdefault(e["category"], []).append(e)
    print("\n按目录：")
    for cat, items in sorted(by_cat.items()):
        print(f"  {cat}: {len(items)} 本, {sum(i['bytes'] for i in items)/1048576:.1f} MiB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
