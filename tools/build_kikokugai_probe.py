#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Rebuild `063-Kikokugai`: read all ten records `script.chs`'s INDX names.

The defect this repairs
-----------------------
`script.chs` is an ARCVE container of **ten records** — the engine's
`textbox.ini` layout sheet plus the nine story scripts `脚本1` … `脚本6` — and its
INDX chunk states every boundary as `<u32 offset><u32 size>`, the rows tiling
the DATA payload from offset 225 to end-of-file.

The flat book was produced by `engine_nitroplus._walk_records`, which *guesses*
framing from a 2/4-byte length prefix. That guess only survives where the
neighbouring bytes happen to look like a length, so it recovered 4 of the 10
records: the BOX sheet plus `脚本2_2` / `脚本4` / `脚本5_1` — 1,281 段 / 30,039 字,
three story chunks out of nine. `engine_nitroplus.parse_pk2` now walks the index
(`pk2_index` + `pk2_names` + `_decode_record`), so all ten come out.

What this script proves before it writes
----------------------------------------
1. the index rows tile the DATA payload and end exactly at the file size;
2. every record carries a `<u24 raw size><0x5A>` header that agrees with its
   decompressed length, and every record decompresses;
3. each script's trailing `<a href>` names its successor, so the reading order
   is 脚本1 → 2 → 2_2 → 3 → 4 → 4_2 → 5_1 → 5_2 → 6 (index order = play order);
4. replaying only the three chunks the old book had reproduces that book
   record for record (1,281 段 / 30,039 字, byte-identical) — which is what
   licenses calling this an *addition* of missing text, not a re-extraction
   that could silently reword what was already there.

Output
------
`data/nitro_records/063-Kikokugai.json` — overwritten (this file is the body
text; the structural `-tree` edition is a separate deliverable and is left
alone, so it now lags behind by ~10 万字).
`data/engine_trials/kikokugai_fix.json` — evidence pack + per-record table.
"""
from __future__ import annotations

import collections
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_nitroplus as N  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
ARCHIVE = Path(r"F:\Galgame\_extract\063-Kikokugai\script.chs")
BOOK = DATA / "nitro_records" / "063-Kikokugai.json"
TRIAL = DATA / "engine_trials" / "kikokugai_fix.json"
ROOT = "063-Kikokugai"
CODEC = "gbk"           # tags stay cp932; decode_mixed_gbk repairs them per span
HREF = re.compile(r"<a\s+href=\"([^\"]*)\"", re.I)
# the records the guess-based walk happened to catch, in the order it walked
OLD_CHUNKS = (0, 3, 5, 7)


def load_archive() -> tuple[bytes, list[tuple[int, int]], list[str], list[bytes]]:
    """Read the container through its index and check the framing end to end."""
    raw = ARCHIVE.read_bytes()
    if raw[:5] != N.ARCVE_MAGIC:
        raise SystemExit(f"{ARCHIVE}: not an ARCVE container")
    entries = N.pk2_index(raw)
    names = N.pk2_names(raw)
    docs = N.parse_pk2(raw)
    if len(names) != len(entries) + 1:
        raise SystemExit(f"名字表 {len(names)} 项 vs 索引 {len(entries)} 条：表首应是归档自身")
    if len(docs) != len(entries):
        raise SystemExit(f"parse_pk2 只解出 {len(docs)}/{len(entries)} 条记录")
    end = entries[-1][0] + entries[-1][1]
    if end != len(raw):
        raise SystemExit(f"索引没有铺满文件：末条结束 {end} vs 文件 {len(raw)}")
    if not docs[0].lstrip().startswith(b"[BOX"):
        raise SystemExit("记录 0 不是 [BOX0] 配置表，索引语义不对")
    return raw, entries, names, docs


def chain(scripts: list[str], docs: list[bytes]) -> list[str]:
    """The nine story scripts in reading order, verified against their `<a href>` tail.

    Record `k` is `scripts[k]` (record 0 is the `[BOX0]` sheet, not a script).
    Every script ends by linking to the next one and the last links nowhere; the
    link order must agree with the index order, otherwise the archive's index
    is lying about the sequence and a misordered book would be built silently.
    """
    for k in range(1, len(docs)):
        targets = HREF.findall(N.decode_mixed_gbk(docs[k]))
        want = scripts[k + 1].rsplit(".", 1)[0] if k + 1 < len(scripts) else ""
        got = targets[-1] if targets else ""
        if got != want:
            raise SystemExit(
                f"{scripts[k]} 结尾链接 {got or '（无）'} ≠ 索引下一块 {want or '（应为末块）'}"
            )
    return scripts[1:]


def extract(docs: list[bytes]) -> tuple[list[dict], list[dict], int]:
    """Per record: decode, parse, tag with its record index; then merge globally."""
    tagged: list[dict] = []
    status: list[dict] = []
    k_markers = 0
    for i, blob in enumerate(docs):
        text = N.decode_mixed_gbk(blob)
        k_markers += text.lower().count("<k>")
        recs, st = N.parse_document(text, CODEC)
        tagged.extend(dict(r, rec=i) for r in recs)
        status.extend(st)
    merged = [r for r in N.merge_continuations(tagged) if r["text"]]
    return merged, [s for s in status if s["text"]], k_markers


def replay_old(docs: list[bytes]) -> list[dict]:
    """The chunks the old book had (BOX sheet + 脚本2_2 / 脚本4 / 脚本5_1), replayed.

    Same pipeline, same order the guess-based walk emitted them in, so the old
    book must come back byte-identical. If it does not, the "missing text" story
    is wrong and nothing may be overwritten.
    """
    recs: list[dict] = []
    for i in OLD_CHUNKS:
        recs.extend(N.parse_document(N.decode_mixed_gbk(docs[i]), CODEC)[0])
    return [r for r in N.merge_continuations([dict(r) for r in recs]) if r["text"]]


def per_record_table(
    raw: bytes, recs: list[dict], entries, docs, names, order
) -> list[dict]:
    """Rows/chars per INDX record; a record is credited to the chunk it starts in."""
    rows: dict[int, list[dict]] = collections.defaultdict(list)
    for r in recs:
        rows[r["rec"]].append(r)
    table = []
    for i, (off, size) in enumerate(entries):
        here = rows.get(i, [])
        seg = raw[off : off + size]
        spk = collections.Counter(r["speaker"] for r in here if r["speaker"])
        table.append(
            {
                "record": i,
                "name": names[i + 1],
                "script_no": i,
                "play_order": order.index(names[i + 1]) + 1 if names[i + 1] in order else 0,
                "offset": off,
                "segment_bytes": size,
                "declared_bytes": int.from_bytes(seg[:3], "little"),
                "tag_byte": seg[3],
                "raw_bytes": len(docs[i]),
                "records": len(here),
                "chars": sum(len(r["text"]) for r in here),
                "speech": sum(1 for r in here if r["kind"] == "speech"),
                "narration": sum(1 for r in here if r["kind"] == "narration"),
                "speakers": [[k, v] for k, v in spk.most_common(4)],
                "head": here[0]["text"][:48] if here else "",
            }
        )
    return table


def main() -> int:
    raw, entries, names, docs = load_archive()
    order = chain(names[1:], docs)
    print(f"{ARCHIVE.name}: {len(raw):,} B / INDX {len(entries)} 条记录，索引铺到 {entries[-1][0] + entries[-1][1]:,} = EOF ✓")
    print("名字表（表首是归档自身）：" + "、".join(names[1:]))
    print("阅读顺序（脚本结尾 <a href> 链，与索引同序）：" + " → ".join(n.rsplit(".", 1)[0] for n in order))

    recs, status, k_markers = extract(docs)

    # --- identity guard: this must be the known 残篇, or the known full build --
    # `replay` is chunks 0/3/5/7 through the very same pipeline; those are the
    # four records the guess-based walk had kept. Whatever is on disk must be
    # either that 残篇 (first run, before the fix) or this full build (a re-run);
    # anything else means someone else changed the book and we must not clobber
    # it. `before` is always the replay's numbers, so re-running cannot rewrite
    # history into "before == after".
    disk = json.loads(BOOK.read_text(encoding="utf-8"))["records"]
    replay = replay_old(docs)
    old_rows = len(replay)
    old_chars = sum(len(r["text"]) for r in replay)

    def same(a: list[dict], b: list[dict]) -> bool:
        return len(a) == len(b) and all(
            (x["kind"], x["speaker"], x["text"]) == (y["kind"], y["speaker"], y["text"])
            for x, y in zip(a, b)
        )

    if same(disk, replay):
        print(f"旧书复现：{old_rows} 段 / {old_chars} 字  与 {BOOK.name} 逐条一致 ✓"
              f"（旧书只覆盖 {len(OLD_CHUNKS) - 1} 个脚本块，首次运行）")
    elif not same(disk, recs):
        raise SystemExit(
            f"{BOOK.name} 既不是已知的残篇（{old_rows} 段）也不是本次全量产出（{len(recs)} 段），拒绝覆盖"
        )
    else:
        print(f"磁盘上已是全量版（{len(disk)} 段），本次为幂等重跑；"
              f"历史 before 仍取 3 块回放的 {old_rows} 段 / {old_chars} 字")

    table = per_record_table(raw, recs, entries, docs, names, order)
    print(f"\n{'#':>2} {'记录':<14}{'压缩段':>8}{'原始字节':>9}{'行':>6}{'字':>8}{'对白':>6}{'旁白':>6}  首个说话人")
    print("-" * 96)
    for row in table:
        spk = row["speakers"][0][0] if row["speakers"] else ""
        print(
            f"{row['record']:>2} {row['name']:<14}{row['segment_bytes']:>8}{row['raw_bytes']:>9}"
            f"{row['records']:>6}{row['chars']:>8}{row['speech']:>6}{row['narration']:>6}  {spk}"
        )
        if row["declared_bytes"] != row["raw_bytes"]:
            raise SystemExit(f"记录 {row['record']} 的 <u24> 声明 {row['declared_bytes']} ≠ 实解 {row['raw_bytes']}")

    total_rows, total_chars = len(recs), sum(len(r["text"]) for r in recs)
    with_text = [r for r in table if r["records"]]
    print("-" * 96)
    print(f"合计 {total_rows} 段 / {total_chars} 字；有正文的记录 {len(with_text)}/{len(table)}"
          f"（记录 0 是 [BOX0] 版式表，无正文属正常）")
    if len(with_text) != len(order):
        raise SystemExit("有正文的记录数与脚本块数不一致")
    if sum(r["chars"] for r in table) != total_chars or sum(r["records"] for r in table) != total_rows:
        raise SystemExit("逐块统计与总计不守恒")
    kept = sum(table[i]["chars"] for i in OLD_CHUNKS)
    if kept != old_chars:
        raise SystemExit(f"旧 3 块在新书里共 {kept} 字 ≠ 原 {old_chars} 字：既有正文被改写了")
    print(f"既有 3 块在新书中仍是 {kept} 字（一字未改，其余 {total_chars - kept:,} 字为新增）")

    speech = sum(1 for r in recs if r["kind"] == "speech")
    narr = sum(1 for r in recs if r["kind"] == "narration")
    body = {
        "root": ROOT,
        "file": ARCHIVE.name,
        "codec": "gbk+mixed",
        "tag": "熟肉",
        "lines_per_click": round((total_rows + len(status)) / max(k_markers, 1), 2),
        "records": [{"kind": r["kind"], "speaker": r["speaker"], "text": r["text"]} for r in recs],
        "status": [{"kind": "status", "speaker": "", "text": s["text"]} for s in status],
    }
    BOOK.write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")

    # --- read back and re-verify -------------------------------------------
    back = json.loads(BOOK.read_text(encoding="utf-8"))
    if back["root"] != ROOT or len(back["records"]) != total_rows:
        raise SystemExit("落盘段数不符")
    if sum(len(r["text"]) for r in back["records"]) != total_chars:
        raise SystemExit("落盘字数不符")
    if [r["text"] for r in back["records"]][:3] != [r["text"] for r in recs][:3]:
        raise SystemExit("落盘顺序不符")
    print(f"\n落盘 -> {BOOK.relative_to(DATA.parent)}：{len(back['records'])} 段 / "
          f"{sum(len(r['text']) for r in back['records'])} 字（原 {old_rows} 段 / {old_chars} 字，"
          f"{total_chars - old_chars:+,} 字）")
    print(f"对白 {speech} / 旁白 {narr} / 状态 {len(status)}；有名对白 "
          f"{sum(1 for r in recs if r['speaker'])}；行/点击 {back['lines_per_click']}")

    TRIAL.parent.mkdir(parents=True, exist_ok=True)
    TRIAL.write_text(
        json.dumps(
            {
                "book": ROOT,
                "source": str(ARCHIVE),
                "engine": "nitroplus ARCVE (INDX offset+size → <u24 size><0x5A> + zlib)",
                "defect": {
                    "what": "engine_nitroplus._walk_records 靠 2/4 字节长度前缀猜边界",
                    "effect": "INDX 的 10 条记录只命中 4 条（[BOX0] + 脚本2_2 + 脚本4 + 脚本5_1）",
                    "old_book": {"records": old_rows, "chars": old_chars, "indx_records_used": 4},
                },
                "archive": {
                    "layout": "ARCVE + 8 字节头（名字表 zlib）；INDX = u32 first_offset + u32 flags + N×12B 行（4B 无意义标记 + u32 offset + u32 size）+ 4B 哨兵；DATA 各条为 <u24 原始长度><0x5A> + zlib",
                    "file_bytes": len(raw),
                    "indx_records": len(entries),
                    "index_tiles_to_eof": entries[-1][0] + entries[-1][1] == len(raw),
                    "names": names,
                    "chain": [n.rsplit(".", 1)[0] for n in order],
                    "note": "行首 4 字节不能当 magic：script.chs 是 ZEAS，日文 SCRIPT.PK2 每行都不同；可靠不变量是 offset+size 铺满 DATA 段",
                },
                "before": {"records": old_rows, "chars": old_chars},
                "after": {
                    "records": total_rows,
                    "chars": total_chars,
                    "delta_chars": total_chars - old_chars,
                    "speech": speech,
                    "narration": narr,
                    "status": len(status),
                    "named_speech": sum(1 for r in recs if r["speaker"]),
                    "chunks_with_text": len(with_text),
                    "chunks_total": len(table),
                },
                "table": table,
                "verification": {
                    "old_book_replayed_from_3_chunks": True,
                    "old_book_records": len(replay),
                    "old_book_chars": old_chars,
                    "index_tiles_to_eof": True,
                    "declared_bytes_match": True,
                    "per_record_sums_match_total": True,
                },
                "notes": [
                    "正文按索引顺序（=href 链=9 块剧情顺序）排列，全局 merge_continuations 会把跨块断句接回，"
                    "归属记在起始块上，因此逐块行数之和 == 总行数。",
                    "说话人沿用 engine_nitroplus 的 <VOICE>/<bustup>/【名字】约定；汉化补丁没翻立绘名，"
                    "故人名仍是 cp932 原文，且带立绘姿势后缀（如 タオロー空手）——与旧书一致，非本轮引入。",
                    "063-Kikokugai-tree.json（结构版，1,281 段）本轮未动，现在落后于正文版约 9.9 万字，"
                    "需要下一轮按 9 块重建。",
                ],
            },
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )
    print(f"证据包 -> {TRIAL.relative_to(DATA.parent)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
