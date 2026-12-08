#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""`063-Kikokugai` -> act tree, text untouched — and a warning about what is missing.

The archive, read properly
--------------------------
`script.chs` is an ARCVE container with **10 records**, and its INDX chunk states
each one explicitly (`<u32 offset><u32 size>` tiling the payload, every record a
4-byte header + zlib stream).  `engine_nitroplus._walk_records` instead *guesses*
record framing with a 2/4-byte length prefix; on this file it resynchronises and
recovers only 4 of the 10 records, which is why the flat book is 1,281 段 /
30,039 字 — three story chunks out of nine.

Reading the index gives the whole chain (each chunk ends with an `<a href>` to
the next script):

    脚本1 → 脚本2 → 脚本2_2 → 脚本3 → 脚本4 → 脚本4_2 → 脚本5_1 → 脚本5_2 → 脚本6

and the flat record holds **脚本2_2, 脚本4, 脚本5_1** only:

    chunk  3  脚本2_2   45,807 字原始   → 记录 528 段 / 12,001 字
    chunk  5  脚本4     51,990         → 记录 443 段 / 10,549 字
    chunk  7  脚本5_1   31,353         → 记录 310 段 /  7,489 字

The missing six chunks (脚本1, 2, 3, 4_2, 5_2, 6) are ~99,000 字 of Chinese text
that never reached the flat record.  This builder must not change the character
count, so the book is emitted as a 残篇: the three present chapters, plus an
appendix that names what is missing and how to get it (`build_kikokugai_probe.py`
already reads the index correctly).

Text is never edited and no record is dropped: all 1,281 段 / 30,039 字 of the
flat record are re-emitted.

Output: data/nitro_records/063-Kikokugai-tree.json (new file; the flat record
stays), plus an entry in data/engine_trials/struct_short.json.
"""
from __future__ import annotations

import collections
import json
import re
import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_nitroplus as N  # noqa: E402
from emit import TEXT_KINDS, write_book  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
ORIG = DATA / "nitro_records" / "063-Kikokugai.json"
TRIAL = DATA / "engine_trials" / "struct_short.json"
ROOT = "063-Kikokugai-tree"
ARCHIVE = Path(r"F:\Galgame\_extract\063-Kikokugai\script.chs")

HREF = re.compile(r"<a\s+href=\"([^\"]*)\"", re.I)
# the chain, as the `<a href>` targets spell it out
CHAIN = ["脚本1", "脚本2", "脚本2_2", "脚本3", "脚本4", "脚本4_2", "脚本5_1", "脚本5_2", "脚本6"]
PRESENT = {3: "脚本2_2", 5: "脚本4", 7: "脚本5_1"}

PART = "第一部　残篇（原作 9 个脚本块中的 3 块：脚本2_2／脚本4／脚本5_1）"
APPENDIX = "附录　残缺清单（本书缺 脚本1・2・3・4_2・5_2・6 六块）"


def merge_trial(book: str, payload: dict) -> None:
    TRIAL.parent.mkdir(parents=True, exist_ok=True)
    doc = json.loads(TRIAL.read_text(encoding="utf-8")) if TRIAL.exists() else {}
    doc[book] = payload
    TRIAL.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")


def index_chunks(path: Path) -> list[bytes]:
    """Every record the INDX chunk declares, decompressed (4-byte head + zlib)."""
    raw = path.read_bytes()
    if raw[:5] != b"ARCVE":
        raise SystemExit(f"{path}: not an ARCVE container")
    indx = raw.find(b"INDX")
    data = raw.find(b"DATA", indx)
    ents: list[tuple[int, int]] = []
    p = raw.find(b"ZEAS", indx + 8)
    while 0 <= p < data:
        off, size = struct.unpack_from("<II", raw, p + 4)
        if size:
            ents.append((off, size))
        p = raw.find(b"ZEAS", p + 12)
    return [zlib.decompress(raw[off + 4 : off + size]) for off, size in ents]


def chain_names(chunks: list[bytes]) -> list[str]:
    """Name each chunk from the `<a href>` its predecessor points at."""
    names = [CHAIN[0]]
    for blob in chunks:
        text = N.decode_mixed_gbk(blob)
        targets = HREF.findall(text)
        # the href value is cp932 written inside a GBK file; repair it to read
        target = N.repair_tag(targets[-1], "gbk") if targets else ""
        if target in CHAIN:
            names.append(target)
    return names


def replay() -> tuple[list[dict], int]:
    """The flat book's records, each tagged with its document index."""
    docs = N.load_scripts(ARCHIVE)
    codec = N.detect_codec(docs)
    tagged: list[tuple[dict, int]] = []
    for i, blob in enumerate(docs):
        text = N.decode_text(blob, codec)
        recs, _status = N.parse_document(text, codec)
        tagged.extend((r, i) for r in recs)
    out: list[dict] = []
    for rec, src in tagged:
        if not rec["text"]:
            continue
        if out:
            prev = out[-1]
            same = prev["speaker"] == rec["speaker"] and prev["kind"] == rec["kind"]
            open_end = not re.search(
                r"[\u3002\uff01\uff1f\u2026\u300d\u300f\uff09)！？]$", prev["text"].rstrip()
            )
            starts = rec["text"].startswith(("「", "『", "【"))
            if same and open_end and not starts and rec["kind"] != "status":
                prev["text"] = prev["text"] + rec["text"]
                continue
        out.append({"kind": rec["kind"], "speaker": rec["speaker"], "text": rec["text"], "doc": src})
    return out, len(docs)


def main() -> int:
    recs, ndocs = replay()
    flat = json.loads(ORIG.read_text(encoding="utf-8"))["records"]
    flat = [r for r in flat if r["kind"] in TEXT_KINDS]
    if len(recs) != len(flat) or any(
        a["kind"] != b["kind"] or a["speaker"] != b["speaker"] or a["text"] != b["text"]
        for a, b in zip(recs, flat)
    ):
        raise SystemExit("replay 与平铺记录不一致，拒绝重建")
    orig_n, orig_c = len(flat), sum(len(r["text"]) for r in flat)
    print(f"回放校验：{orig_n} 段 / {orig_c} 字  与原记录逐条一致 ✓（{ndocs} 个文档）")

    chunks = index_chunks(ARCHIVE)
    if len(chunks) != 10 or not chunks[0].lstrip().startswith(b"[BOX"):
        raise SystemExit(f"INDX 应为 BOX 配置 + 9 个脚本块，实得 {len(chunks)} 块")
    scripts = chunks[1:]
    names = chain_names(scripts)
    sizes = [len(c) for c in scripts]
    print(f"INDX 解码出 {len(scripts)} 个脚本块：" + "・".join(f"{names[i] or '?'}={sizes[i]}" for i in range(len(scripts))))
    if len(names) != 9:
        raise SystemExit(f"脚本块应为 9 个，实得 {len(names)}")

    docs = N.load_scripts(ARCHIVE)
    doc_chunk: dict[int, int] = {}
    for i, blob in enumerate(docs):
        if blob.strip().startswith(b"[BOX"):
            doc_chunk[i] = 0
            continue
        if len(blob) not in sizes:
            raise SystemExit(f"文档 {i} 长度 {len(blob)} 不在索引里")
        doc_chunk[i] = sizes.index(len(blob)) + 1      # chunk 0 is the BOX config
    print("文档→脚本块：" + "，".join(f"doc{i}→{names[c - 1] if c else 'BOX'}（块{c}）" for i, c in doc_chunk.items()))

    by_doc: dict[int, list[dict]] = collections.defaultdict(list)
    for r in recs:
        by_doc[r["doc"]].append(r)

    out: list[dict] = []
    parts: list[dict] = []
    out.append({"kind": "part", "speaker": "", "text": PART})
    parts.append({"part": PART, "sections": []})
    for i, blob in enumerate(docs):
        if doc_chunk[i] == 0:
            continue
        chunk_no = doc_chunk[i]            # 1-based, matches `names`
        script = names[chunk_no - 1]
        pos = CHAIN.index(script) if script in CHAIN else -1
        prev = CHAIN[pos - 1] if pos > 0 else "（本篇开头）"
        nxt = CHAIN[pos + 1] if 0 <= pos < len(CHAIN) - 1 else "（本篇结尾）"
        recs_here = by_doc.get(i, [])
        n = len(recs_here)
        c = sum(len(r["text"]) for r in recs_here)
        sec = f"第{len(parts[-1]['sections']) + 1}幕　{script}　（archive 第 {chunk_no}/9 块；前接 {prev}、后接 {nxt}）"
        out.append({"kind": "section", "speaker": "", "text": sec})
        out.extend({"kind": r["kind"], "speaker": r["speaker"], "text": r["text"]} for r in recs_here)
        out.append({"kind": "pagebreak", "speaker": "", "text": ""})
        parts[-1]["sections"].append(
            {"section": sec, "chunk": chunk_no, "script": script, "records": n, "chars": c,
             "decompressed_bytes": len(blob)}
        )
        print(f"  {sec[:60]:<62} {n:>4} 段 {c:>6} 字")

    # ---- appendix: name what is missing -----------------------------------
    out.append({"kind": "part", "speaker": "", "text": APPENDIX})
    parts.append({"part": APPENDIX, "sections": []})
    row_lines = []
    for k, (script, size) in enumerate(zip(names, sizes)):
        have = [i for i, ch in doc_chunk.items() if ch == k + 1]
        n = sum(len(by_doc.get(i, [])) for i in have)
        c = sum(len(r["text"]) for i in have for r in by_doc.get(i, []))
        mark = f"已收（{n} 段 / {c} 字）" if have else "缺"
        row_lines.append({"chunk": k + 1, "script": script, "bytes": size, "status": mark})
    sec = "九块清单：" + "；".join(f"{r['chunk']}.{r['script']}={r['bytes']}字原始・{r['status']}" for r in row_lines)
    out.append({"kind": "section", "speaker": "", "text": sec})
    out.append(
        {
            "kind": "section",
            "speaker": "",
            "text": (
                "说明：平铺本由 engine_nitroplus._walk_records 的「猜测式定界」产生，"
                "只命中 10 个记录中的 4 个（BOX 配置 + 3 个脚本块），因此本书缺 脚本1／脚本2／脚本3／"
                "脚本4_2／脚本5_2／脚本6 六块。按 INDX 的 offset+size 逐块解压即可补齐，"
                "入口见 tools/build_kikokugai_probe.py；补齐会改变字数，故本次未做。"
            ),
        }
    )
    out.append({"kind": "pagebreak", "speaker": "", "text": ""})
    parts[-1]["sections"].append({"section": "残缺清单与补齐方法（2 节，无正文）", "records": 0, "chars": 0})

    body = [r for r in out if r["kind"] in TEXT_KINDS]
    n, c = len(body), sum(len(r["text"]) for r in body)
    print(f"\n正文合计 {n} 段 / {c} 字   原书 {orig_n} 段 / {orig_c} 字")
    if n != orig_n or c != orig_c:
        raise SystemExit("字数/段数不守恒，拒绝写盘")

    out_path = write_book(
        root=ROOT,
        records=out,
        file="script.chs",
        codec="gbk",
        engine="nitroplus ARCVE",
        tag="熟肉",
        title="鬼哭街 The Cyber Slayer（残篇・章别编）",
        note=(
            "⚠ 本记录只覆盖 script.chs 的 3/9 个脚本块（脚本2_2／脚本4／脚本5_1，共 30,039 字）："
            "原平铺本由 _walk_records 的猜测定界产生，10 个记录只命中 4 个，"
            "缺 脚本1・2・3・4_2・5_2・6 约 9.9 万字。按 INDX 的 offset+size 逐块解压可补齐"
            "（tools/build_kikokugai_probe.py），但会改变字数，故本轮只做结构不改正文。"
            "结构上 3 块各成一幕（脚本字串链 脚本1→2→2_2→3→4→4_2→5_1→5_2→6）。"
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
            "source": str(ARCHIVE),
            "engine": "nitroplus ARCVE (INDX offset+size)",
            "parts": parts,
            "total": {"parts": len(parts), "records": n, "chars": c},
            "flat": {"records": orig_n, "chars": orig_c},
            "evidence": {
                "indx_chunks": row_lines,
                "chain": CHAIN,
                "doc_to_chunk": {f"doc{i}": doc_chunk[i] for i in doc_chunk},
                "leaf8_walk_records_found": 4,
            },
            "blocking_issue": (
                "平铺记录只含 9 个脚本块中的 3 个（脚本2_2／脚本4／脚本5_1）；"
                "缺 脚本1・2・3・4_2・5_2・6，约 9.9 万字未进正文本。"
                "补齐方法与证据见 build_kikokugai_probe.py／indx_chunks。"
            ),
        },
    )
    print(f"结构诊断 -> {TRIAL.relative_to(DATA.parent)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
