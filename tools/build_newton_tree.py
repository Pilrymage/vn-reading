#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""103-Newton And the Apple Tree -- rebuild the flat dump as the real route tree.

Evidence (byte-level, from `scene.int`)
--------------------------------------
The KIF archive is **name-sorted**, not story-sorted: entry 1 is `ali_001.cst`,
so every `ali_*` script sits at the front of the table.  The CSTL localisation
overlay inherits that order (paired CatScene indices rise monotonically), which
is why the current book opens in the middle of 爱丽丝's material instead of at
the game's first scene.

Two handles pin the real blocks without guessing:

  * **the digit field of each entry name** (digits survive the name obfuscation).
    The overlay splits into five *independently numbered* runs:
        001–033  main line      (137 blobs, pcm label `com`)
        001–007  `emy`          (15 blobs)
        001–009  `har`          (41 blobs)
        001–008  `lav`          (51 blobs)
        002–006  `yts`          (18 blobs)
        001–010  `ali`          (31 blobs, at the very front of the archive)
    plus two unnumbered blocks (22 tiny blobs = short bits, 20 blobs = the
    post-route extra H scenes).
  * **content continuity**: entry 572 (the `com` run) opens with 「仿佛在梦里又
    做了另一个梦……」 -- the protagonist waking up in 1687, i.e. the game's first
    scene; 709 continues 708 verbatim (艾米 crying).  So the `com` run is the
    trunk and the numbered runs are the hop-off routes (途中下車), exactly as the
    walkthroughs describe (四五/ラビ unlocked first, then 春/エミー, アリス last).

Therefore the trunk is moved to the front and the `ali` block + the two
unnumbered blocks go to the end.  Within a part, consecutive `.cst` entries that
share a scene number become one `section`, so every chapter boundary is a real
`nmsg`/file boundary of the CSTL layer.

Body records are copied verbatim (only their block order changes); no line is
edited or dropped.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from emit import stats, write_book  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
OLD = DATA / "nitro_records" / "103-Newton And the Apple Tree.json"
NEW_ROOT = "103-Newton And the Apple Tree-tree"

BODY = {"speech", "narration", "text", "choice"}
FIRST_CSTL, LAST_CSTL = 499, 833

# (CSTL entry range, part title, heroine code for the per-scene label)
BLOCKS: list[tuple[int, int, str, str]] = [
    (572, 708, "第一部　共通路（场景 001–033・途中下车式主线）", "com"),
    (709, 723, "第二部　艾米线（场景 001–007）", "emy"),
    (724, 764, "第三部　春线（场景 001–009）", "har"),
    (765, 815, "第四部　拉维线（场景 001–008）", "lav"),
    (816, 833, "第五部　四五线（场景 002–006）", "yts"),
    (499, 529, "第六部　爱丽丝线（场景 001–010・True）", "ali"),
    (530, 551, "第七部　短篇（无编号 .cst・小剧场）", ""),
    (552, 571, "第八部　追加 H 剧情（各线通关后解锁）", ""),
]
HERO = {"ali": "爱丽丝", "lav": "拉维", "har": "春", "emy": "艾米", "yts": "四五",
        "com": "共通"}


def split_blobs(recs: list[dict]) -> list[list[dict]]:
    """The overlay writes one CSTL blob then one `pagebreak`; split on those."""
    blobs: list[list[dict]] = []
    cur: list[dict] = []
    for r in recs:
        if r["kind"] == "pagebreak":
            blobs.append(cur)
            cur = []
            continue
        if r["kind"] in BODY:
            cur.append(r)
    if cur:
        blobs.append(cur)
    return blobs


def main() -> None:
    old = json.loads(OLD.read_text(encoding="utf-8"))
    recs = old["records"]
    before = stats([r for r in recs if r["kind"] in BODY])
    body_all = [r for r in recs if r["kind"] in BODY]
    print(f"old: {len(recs)} records / {before['chars']:,} chars  "
          f"parts={sum(1 for r in recs if r['kind']=='part')} "
          f"pagebreaks={sum(1 for r in recs if r['kind']=='pagebreak')}")

    blobs = split_blobs(recs)
    if len(blobs) != LAST_CSTL - FIRST_CSTL + 1:
        raise SystemExit(f"expected {LAST_CSTL-FIRST_CSTL+1} CSTL blobs, "
                         f"got {len(blobs)}")
    print(f"blobs={len(blobs)}  first={blobs[0][0]['text'][:28]!r}")
    print(f"blob[73] (entry 572)={blobs[572-FIRST_CSTL][0]['text'][:28]!r}")
    if not blobs[0][0]["text"].startswith("「艾米小姐"):
        raise SystemExit("blob 0 is not CSTL entry 499 -- order assumption broken")
    if not blobs[572 - FIRST_CSTL][0]["text"].startswith("仿佛在梦里"):
        raise SystemExit("entry 572 is not the trunk opening -- assumption broken")

    # scene numbers: the digit field of each entry name survives the name
    # obfuscation, so the entry table alone gives every blob's scene number.
    import engine_cs2_newton as E

    _raw, ents = E.read_kif(E.GAME / "scene.int")
    SCNUM: dict[int, str] = {}
    for e in ents:
        if e["i"] < FIRST_CSTL:
            continue
        m = re.search(r"_([0-9]{2,4})", e["name_raw"].decode("latin1", "replace"))
        SCNUM[e["i"]] = m.group(1) if m else ""
    print(f"scene numbers read for {len(SCNUM)} CSTL entries "
          f"(numbered={sum(1 for v in SCNUM.values() if v)})")

    out: list[dict] = []
    used: set[int] = set()
    for lo, hi, title, code in BLOCKS:
        out.append({"kind": "part", "speaker": "", "text": title})
        prev = None
        cnt = 0
        for ent in range(lo, hi + 1):
            idx = ent - FIRST_CSTL
            if idx < 0 or idx >= len(blobs):
                raise SystemExit(f"entry {ent} outside the blob table")
            used.add(idx)
            num = SCNUM.get(ent, "")
            if num != prev:
                cnt = 0
                head = (f"▸ 场景 {num}" if num else "▸ 无编号场景")
                if code:
                    head += f"　{code}（{HERO.get(code, code)}）"
                out.append({"kind": "section", "speaker": "", "text": head})
                prev = num
            cnt += 1
            out.extend(blobs[idx])
            out.append({"kind": "pagebreak", "speaker": "", "text": ""})
    missing = sorted(set(range(len(blobs))) - used)
    print(f"blobs placed={len(used)} missing={missing[:10]}")

    after = stats([r for r in out if r["kind"] in BODY])
    old_text = "".join(r["text"] for r in body_all)
    new_text = "".join(r["text"] for r in out if r["kind"] in BODY)
    print(f"new: {len(out)} records / {after['chars']:,} chars")
    same_multiset = sorted(old_text) == sorted(new_text)
    print(f"char delta = {after['chars'] - before['chars']}  "
          f"same character multiset = {same_multiset}")
    print(f"structure records: {sum(1 for r in recs if r['kind'] in ('part','section'))}"
          f" -> {sum(1 for r in out if r['kind'] in ('part','section'))}")
    if after["chars"] != before["chars"] or not same_multiset:
        raise SystemExit("body text changed -- refusing to write")

    write_book(
        root=NEW_ROOT, records=out, file=old["file"], codec=old["codec"],
        engine=old["engine"],
        note="结构版：正文与 `103-Newton And the Apple Tree.json` 逐字相同，只改了块顺序与"
             "结构记录。KIF 条目表按文件名排序（entry 1 = `ali_001.cst`），所以原记录从中途的"
             "爱丽丝块开始；CSTL 层五段独立编号（com 001–033 / emy 001–007 / har 001–009 / "
             "lav 001–008 / yts 002–006 / ali 001–010）＋两段无编号块给出真实分块。"
             "主线块以「仿佛在梦里又做了另一个梦」开场（1687 年醒来的第一幕）、entry 709 紧接 708，"
             "据此把主线提到最前、爱丽丝线与两段追加块移到末尾。scene 号固定 6 位取自条目名数字段。",
    )


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
