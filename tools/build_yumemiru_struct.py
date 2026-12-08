#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Structure probe for 106-Yume Miru Kusuri.

Answers four questions the tree needs, all from the container itself:
  1. which scripts are byte-identical to a script in another family
     (= shared scene printed in more than one route family),
  2. where ending markers (終/完/END/おわり/ＦＩＮ) appear,
  3. what the 3 choice records actually are, and whether other menus exist
     in the payload but were lost by the １．２．３．split,
  4. per-family opening/closing lines, to see how each route starts/ends.

Read-only.
"""
from __future__ import annotations

import hashlib
import io
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_ruf as R  # noqa: E402

RIO = Path(r"F:\Galgame\_extract\106-Yume Miru Kusuri\梦见之药\rio.arc")
END_MARKS = "終完ENDおわりＦＩＮフィンエンドエピローグ後日談"
END_RE = re.compile(r"(終|完|END|おわり|ＦＩＮ|フィン|エピローグ|後日談|完結|happy|bad)", re.I)
MARK_RE = re.compile(r"[１-９][．.]")


def main() -> int:
    data = RIO.read_bytes()
    entries, _ = R.read_index(data)
    scripts = {}
    for name, size, off in entries:
        if name in R.SYSTEM_SCRIPTS:
            continue
        blob = R.unrot(data[off:off + size])
        recs, st = R.parse_script(blob)
        scripts[name] = (blob, recs, st, size, off)

    # ---- 1. exact duplicate scene payloads across families -----------------
    print("== 1. byte-identical payloads ==")
    by_hash = defaultdict(list)
    for name, (blob, recs, st, size, off) in scripts.items():
        by_hash[hashlib.sha1(blob).hexdigest()].append(name)
    dup = {h: v for h, v in by_hash.items() if len(v) > 1}
    print("duplicate groups:", len(dup))
    for h, v in dup.items():
        print("  ", sorted(v))

    # duplicate *text* runs regardless of binary framing
    print("\n== 1b. identical text-stream signatures ==")
    by_text = defaultdict(list)
    for name, (blob, recs, st, size, off) in scripts.items():
        sig = hashlib.sha1("\u0001".join(r["text"] for r in recs).encode()).hexdigest()
        by_text[sig].append(name)
    for sig, v in by_text.items():
        if len(v) > 1:
            print("  ", sorted(v))

    # ---- 2. ending markers ------------------------------------------------
    print("\n== 2. ending-marker lines (last 3 records of each script) ==")
    for name in sorted(scripts):
        blob, recs, st, size, off = scripts[name]
        tail = recs[-3:]
        joined = " / ".join(r["text"][:40] for r in tail)
        if any(END_RE.search(r["text"]) for r in tail):
            print(f"  {name:<10} {joined}")
    print("\n== 2b. any record containing 終 / 完 / END ==")
    hits = 0
    for name in sorted(scripts):
        blob, recs, st, size, off = scripts[name]
        for k, r in enumerate(recs):
            if END_RE.search(r["text"]):
                print(f"  {name:<10} [{k:4d}/{len(recs)}] {r['text'][:64]}")
                hits += 1
    print("  hits:", hits)

    # ---- 3. menus ---------------------------------------------------------
    print("\n== 3. choice records on disk / menu runs in payload ==")
    for name in sorted(scripts):
        blob, recs, st, size, off = scripts[name]
        for k, r in enumerate(recs):
            if r["kind"] == "choice":
                print(f"  CHOICE {name:<10} [{k:4d}] {r['text']!r}")
        for pos, run in R.split_runs(blob):
            try:
                s = run.decode("cp950")
            except UnicodeDecodeError:
                continue
            marks = MARK_RE.findall(s)
            if len(marks) >= 2:
                print(f"  MENU   {name:<10} @{pos:6d} n={len(marks)} {s[:110]!r}")

    # ---- 4. family openings / closings -----------------------------------
    print("\n== 4. family opening & closing lines ==")
    fams = defaultdict(list)
    for name in scripts:
        fams[name.split("_")[0]].append(name)
    for fam in sorted(fams):
        items = sorted(fams[fam], key=R.chapter_key)
        first, last = items[0], items[-1]
        print(f"\n-- {fam}: {len(items)} scripts, first={first} last={last}")
        for tag, nm in (("open", first), ("close", last)):
            blob, recs, st, size, off = scripts[nm]
            print(f"   {tag} {nm}:")
            sel = recs[:4] if tag == "open" else recs[-6:]
            for r in sel:
                who = f"<{r['speaker']}> " if r["speaker"] else ""
                print(f"     {who}{r['text'][:74]}")
    return 0


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    raise SystemExit(main())
