#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe: map every `048-Myth` record to the Ren'Py `label` it came from.

`extract_renpy.py` concatenates the `Say` nodes of every `.rpyc` in
`scenario.rpa` in archive order and throws the label structure away, so the
shipped flat book has no scene boundaries.  This probe replays the *same* walk
with a label cursor attached (top-level `Label` statements carry `.name`) and
verifies the replay against the shipped file record for record.

Usage:
    python build_myth_probe.py --files    # archive order + per-file label census
    python build_myth_probe.py --labels   # label order with sizes
    python build_myth_probe.py --verify   # identity check only
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_renpy as RN  # noqa: E402
import engine_renpy_ast as RA  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
RECORD = DATA / "nitro_records" / "048-Myth.json"
ARCHIVE = Path(r"F:\Galgame\_extract\048-Myth\MYTH\game\scenario.rpa")


def scripts() -> list[tuple[str, bytes]]:
    """(name, blob) for every `.rpyc` in the archive, in index order."""
    raw = ARCHIVE.read_bytes()
    index = RN.read_index(raw)
    out = []
    for name, segs in index.items():
        if not name.lower().endswith(".rpyc"):
            continue
        out.append((name, b"".join(raw[o:o + ln] for o, ln in segs)))
    return out


def walk_labelled(node, out: list[dict], label: str, depth: int = 0) -> None:
    """`RA.walk` with the enclosing label carried along.

    Same recursion order and same test as the shared walker, so the emitted
    sequence is what the shipped book contains; only the private `label` key is
    new.
    """
    if depth > 40 or node is None:
        return
    if isinstance(node, (list, tuple)):
        for item in node:
            walk_labelled(item, out, label, depth + 1)
        return
    if isinstance(node, dict):
        for item in node.values():
            walk_labelled(item, out, label, depth + 1)
        return
    if not isinstance(node, RA.Stub):
        return
    name = type(node).__name__
    if name == "Label":
        lab = getattr(node, "name", None)
        if isinstance(lab, str) and lab.strip():
            label = lab.strip()
        walk_labelled(getattr(node, "block", None), out, label, depth + 1)
        return
    what = getattr(node, "what", None)
    who = getattr(node, "who", None)
    if isinstance(what, str) and what.strip():
        out.append(
            {
                "kind": "speech" if isinstance(who, str) and who.strip() else "narration",
                "speaker": who.strip() if isinstance(who, str) else "",
                "text": what.strip(),
                "label": label,
            }
        )
    for key, val in list(node.__dict__.items()):
        if key in ("what", "who"):
            continue
        if isinstance(val, (RA.Stub, list, tuple)):
            walk_labelled(val, out, label, depth + 1)


def replay() -> list[dict]:
    out: list[dict] = []
    for _name, blob in scripts():
        ast = RA.load_ast_bytes(blob)
        if ast is None:
            continue
        body = ast[1] if isinstance(ast, tuple) and len(ast) == 2 else ast
        walk_labelled(body, out, "")
    return out


def clean(recs: list[dict]) -> list[dict]:
    """`extract_renpy.main()`'s per-record projection, label kept."""
    import extract_renpy as ER  # noqa: E402

    out = []
    for r in recs:
        if not r["text"]:
            continue
        out.append(
            {
                "kind": r["kind"],
                "speaker": ER.clean_speaker(r["speaker"]),
                "text": r["text"],
                "label": r["label"],
            }
        )
    return out


def verify() -> list[dict]:
    got = clean(replay())
    orig = json.loads(RECORD.read_text(encoding="utf-8"))["records"]
    same = len(got) == len(orig) and all(
        a["kind"] == b["kind"] and a["speaker"] == b["speaker"] and a["text"] == b["text"]
        for a, b in zip(got, orig)
    )
    print(f"replay 记录 {len(got)} 条 / 原书 {len(orig)} 条 -> {'完全一致' if same else '不一致'}")
    if not same:
        for i, (a, b) in enumerate(zip(got, orig)):
            if a["kind"] != b["kind"] or a["speaker"] != b["speaker"] or a["text"] != b["text"]:
                print(f"  首个分歧 @{i}:\n   replay={a}\n   orig  ={b}")
                break
        print(f"  长度差 {len(got) - len(orig):+d}")
    return got


def files() -> None:
    for name, blob in scripts():
        recs = clean(replay_one(blob))
        labs = [r["label"] for r in recs]
        print(f"{name:<34} {len(recs):>6} 段  标签数 {len(dict.fromkeys(labs))}")


def replay_one(blob: bytes) -> list[dict]:
    ast = RA.load_ast_bytes(blob)
    if ast is None:
        return []
    body = ast[1] if isinstance(ast, tuple) and len(ast) == 2 else ast
    out: list[dict] = []
    walk_labelled(body, out, "")
    return out


def labels() -> None:
    recs = verify()
    order: list[str] = []
    agg: dict[str, dict] = {}
    for r in recs:
        lab = r["label"] or "(无标签)"
        if lab not in agg:
            agg[lab] = {"n": 0, "chars": 0, "first": ""}
            order.append(lab)
        agg[lab]["n"] += 1
        agg[lab]["chars"] += len(r["text"])
        if not agg[lab]["first"]:
            agg[lab]["first"] = r["text"][:26]
    print(f"{'label':<34} {'段':>6} {'字':>8}  首句")
    for lab in order:
        a = agg[lab]
        print(f"{lab:<34} {a['n']:>6} {a['chars']:>8}  {a['first']}")
    print(f"\n标签数 {len(order)}  记录 {sum(a['n'] for a in agg.values())}")


def main() -> int:
    if "--files" in sys.argv:
        files()
        return 0
    if "--labels" in sys.argv:
        labels()
        return 0
    verify()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
