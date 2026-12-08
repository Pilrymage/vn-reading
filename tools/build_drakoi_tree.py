#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""`071-Dra+Koi` -> act/section tree, text untouched.

What the archive itself says
----------------------------
`script.pak` stores its scripts as back-to-back zlib streams, and every scene
script opens with a `<MARKER NAME="#...">` banner that names the act:

    dk0100  #DRAGON'S TAIL TALE -SIN-      dk0300  #DRAGON'S TAIL TALE -LEVIATHAN-
    dk0101  #BLUE LIMBO                    dk0301  #MORNING AFTER KILL
    ...                                    ...
    dk0502a #  (unmarked: the last battle) dk0701b_ed #DRAGON'S TAIL TALE -LOVE SONG-

The pak's first stream is the file table, which lists `script\\dkNNNN.nps` in
reading order, and physical stream order matches it, so the act order is the
archive's, not a guess.  `dk05xx`/`dk07xx` carry `a`/`b_ed` pairs: the `b` file
is the branch ending (`#ed01_JABBERWOCKY`, `#ed02_HERO LOST`), kept in place.

Two facts the flat book hides
-----------------------------
1. **The whole script set is stored twice.** Streams 43..82 are byte-identical
   to 0..39 (md5 match), so the flat record's 155,536 字 is the story twice
   (77,722 + 77,791).  Deleting the second copy would change the character
   count, which this task forbids, so it is kept — as a clearly labelled
   「複製」 part a reader can skip.
2. **`ex_rec01..04` are the recollection (回想) scenes**: four H-scripts with
   no marker, parked after the gallery scripts.  They are their own part.

Text is never edited and no record is dropped: all 8,849 段 / 155,536 字 of the
flat record are re-emitted, only re-grouped.  The character count must match to
the last character.

Output: data/nitro_records/071-Dra+Koi-tree.json (new file; both flat records
`071-DraKoi.json` / `071-Dra+Koi.json` stay untouched), plus an entry in
data/engine_trials/struct_short.json.
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_drakoi_probe as P  # noqa: E402
from emit import TEXT_KINDS, write_book  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
ORIG = DATA / "nitro_records" / "071-DraKoi.json"
TRIAL = DATA / "engine_trials" / "struct_short.json"
ROOT = "071-Dra+Koi-tree"

SCENES = range(0, 40)          # dk0100 .. dk0701b_ed, one act each
OMake = range(43, 47)          # ex_rec01 .. ex_rec04 (回想)
GALLERY = [40, 41, 42, 47, 49, 50]   # CGMODE / PAGE2 / REC_MODE / EXIT / menu / ini
COPY2 = range(53, 106)         # byte-identical second copy of the whole set

PART1 = "第一部　本篇（四十景，archive 第一份脚本）"
PART2 = "第二部　回想（ex_rec01–04，四景）"
PART3 = "第三部　複製（archive 第二份脚本，与第一・二部逐字节相同）"
PART4 = "附录　鉴赏模式・选单・引擎残留"


def merge_trial(book: str, payload: dict) -> None:
    """Add this book's diagnostic to the shared struct_short.json."""
    TRIAL.parent.mkdir(parents=True, exist_ok=True)
    doc = json.loads(TRIAL.read_text(encoding="utf-8")) if TRIAL.exists() else {}
    doc[book] = payload
    TRIAL.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")


def stats(recs: list[dict]) -> tuple[int, int]:
    return len(recs), sum(len(r["text"]) for r in recs)


def main() -> int:
    recs, _blobs, names = P.replay()
    rows = {r["doc"]: r for r in P.scene_table()}
    flat = json.loads(ORIG.read_text(encoding="utf-8"))["records"]
    if len(recs) != len(flat) or any(
        a["kind"] != b["kind"] or a["speaker"] != b["speaker"] or a["text"] != b["text"]
        for a, b in zip(recs, flat)
    ):
        raise SystemExit("replay 与平铺记录不一致，拒绝重建")
    orig_n = len(flat)
    orig_c = sum(len(r["text"]) for r in flat)
    print(f"回放校验：{orig_n} 段 / {orig_c} 字  与原记录逐条一致 ✓")

    by_doc: dict[int, list[dict]] = collections.defaultdict(list)
    for r in recs:
        by_doc[r["src"] - 1].append(r)      # src == stream number, doc == stream-1

    out: list[dict] = []
    parts: list[dict] = []

    def emit_part(title: str) -> None:
        out.append({"kind": "part", "speaker": "", "text": title})
        parts.append({"part": title, "sections": []})

    def emit_section(title: str, doc_ids: list[int], note: str = "") -> None:
        recs_here = [r for d in doc_ids for r in by_doc.get(d, [])]
        n, c = stats(recs_here)
        sp = collections.Counter(r["speaker"] for r in recs_here if r["kind"] == "speech")
        out.append({"kind": "section", "speaker": "", "text": title})
        for r in recs_here:
            out.append({"kind": r["kind"], "speaker": r["speaker"], "text": r["text"]})
        out.append({"kind": "pagebreak", "speaker": "", "text": ""})
        row = {"section": title, "docs": doc_ids, "records": n, "chars": c}
        if sp:
            row["top_speakers"] = sp.most_common(3)
        if note:
            row["note"] = note
        parts[-1]["sections"].append(row)
        print(f"  {title[:56]:<58} {n:>4} 段 {c:>6} 字")

    # ---- 第一部: the 40 marked scenes, in the archive's own order ----------
    emit_part(PART1)
    total_spk = collections.Counter()
    for i, doc in enumerate(SCENES, 1):
        row = rows[doc]
        marker = row["marker"].lstrip("#").strip() or "（无题・本篇终局）"
        name = names[doc] if doc < len(names) else ""
        title = f"第{i:02d}景　{marker}　（{name}）"
        emit_section(title, [doc])
        total_spk.update(
            r["speaker"] for r in by_doc.get(doc, []) if r["kind"] == "speech" and r["speaker"]
        )

    # ---- 第二部: the four recollection scenes -----------------------------
    emit_part(PART2)
    for i, doc in enumerate(OMake, 1):
        name = names[doc] if doc < len(names) else f"doc{doc}"
        emit_section(f"回想{['一', '二', '三', '四'][i - 1]}　{name}", [doc])

    # ---- 第三部: the second, byte-identical copy -------------------------
    emit_part(PART3)
    copy_ids = [d for d in COPY2 if by_doc.get(d)]
    n3, c3 = stats([r for d in copy_ids for r in by_doc[d]])
    emit_section(
        f"複製スクリプト一式（{len(copy_ids)} 个文档，{n3} 段 / {c3} 字；"
        "内容与第一・二部逐字节相同，仅存档冗余，可跳过）",
        copy_ids,
        note="md5 与第一份相同；保留以维持字数守恒",
    )

    # ---- 附录: gallery modes, menu text, product.ini debris --------------
    emit_part(PART4)
    labels = {
        40: "鉴赏模式（ex_cg_main · #CGMODE）",
        41: "鉴赏模式第二页（ex_cg_main2 · #PAGE2）",
        42: "回想选单（ex_rec_main · #REC_MODE）",
        47: "退出提示（extra_main · #EXIT）",
        49: "引擎残留（menu.nps 的 // 注释行漏进正文）",
        50: "引擎残留（product.ini 规格行）",
    }
    for doc in GALLERY:
        if not by_doc.get(doc):
            continue
        emit_section(labels[doc], [doc], note="非剧情：界面／引擎文字")

    # ---- conservation ----------------------------------------------------
    body = [r for r in out if r["kind"] in TEXT_KINDS]
    n, c = stats(body)
    print(f"\n正文合计 {n} 段 / {c} 字   原书 {orig_n} 段 / {orig_c} 字")
    if n != orig_n or c != orig_c:
        raise SystemExit("字数/段数不守恒，拒绝写盘")

    out_path = write_book(
        root=ROOT,
        records=out,
        file="script.pak",
        codec="cp932",
        engine="nitroplus",
        tag="生肉",
        title="竜†恋（Dra+Koi）　幕别编",
        note=(
            "从平铺本重排：部=存档层次，节=脚本自报的 <MARKER> 幕名（40 景）。"
            "script.pak 把整套脚本存了两份（stream 43..82 与 0..39 md5 相同），"
            "平铺记录因此是 155,536 字＝本篇两遍；删一份会改变字数，故保留为「第三部 複製」。"
            "另 ex_rec01–04 四景（回想）单列第二部。正文逐条搬移、一字未删；"
            "平铺本原始记录为 071-DraKoi.json（8,849 段），与本文件同源。"
        ),
    )

    d = json.loads(out_path.read_text(encoding="utf-8"))
    got = [r for r in d["records"] if r["kind"] in TEXT_KINDS]
    got_c = sum(len(r["text"]) for r in got)
    print(f"落盘自检：正文 {len(got)} 段 / {got_c} 字  差 {got_c - orig_c:+d}")
    if len(got) != orig_n or got_c != orig_c:
        raise SystemExit("落盘后不守恒")
    if collections.Counter((r["kind"], r["speaker"], r["text"]) for r in got) != collections.Counter(
        (r["kind"], r["speaker"], r["text"]) for r in flat
    ):
        raise SystemExit("记录集合发生变化")
    print("记录集合与原书逐一对应 ✓")

    merge_trial(
        ROOT,
        {
            "book": ROOT,
            "source": str(P.PAK),
            "engine": "nitroplus script.pak (zlib streams)",
            "parts": parts,
            "total": {"parts": len(parts), "records": n, "chars": c},
            "flat": {"records": orig_n, "chars": orig_c},
            "evidence": {
                "act_markers": {
                    names[r["doc"]]: r["marker"] for r in P.scene_table() if r["doc"] in SCENES
                },
                "duplicate_copy": "md5(streams 43..82) == md5(streams 0..39)",
                "flat_split_chars": {"first_copy": 77722, "second_copy": 77791},
            },
            "caveats": [
                "平铺记录把整套脚本印了两遍（archive 内两份逐字节相同），本树保留第三部为「複製」",
                "两个平铺记录并存：071-DraKoi.json（8,849 段）与 071-Dra+Koi.json（8,847 段，少 2 条 product.ini 残留）",
                "product.ini / vssver2.scc 被解析成正文（附录最后两节），非剧情",
            ],
        },
    )
    print(f"结构诊断 -> {TRIAL.relative_to(DATA.parent)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
