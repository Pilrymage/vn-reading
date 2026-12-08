#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""037-Iwaihime / 祝姬 (iw2 engine) -- 章 -> 話 tree.

Why the old record had only 6 chapters
-------------------------------------
`data/l/2.m` decompresses to a 3-bank string pool (bank = `u32 table_len` +
absolute offset table + NUL-terminated UTF-8 pool; both big banks hit the
40960-byte table cap, i.e. 10239 strings each, so "N blocks" is a container
limitation rather than a story unit).  The old extractor only recognised the 6
chapter cards it knew (`咒姬/幻姬/歌姬/痕姬/祝姬/结姬`).

The pool actually carries 15 title cards.  `0.m` (Japanese, Shift-JIS) spells
them with their readings, which is how the missing ones were found; every one of
them sits at the same pool index in `2.m`:

     90 呪姫（ノロイヒメ）        1940 幻姫           3605 歌姫
   5263 痕姫                7383 鹿神姫（ロクガミヒメ）  9775 鹿神姫
  10015 鹿神姫              10088 鹿神姫            10207 美濃部 鼎
  11764 布川 莉里杏         13384 春宮 椿子         14848 黒神 十重
  16197 シャチホコ・グレートデイズ   17844 祝姫       18269 結姫

`data/sn.bin` (the flow script) names the same units -- GameStart, Noroihime,
Maboroshihime, Utahime, Kizuatohime, Rokugamihime BAD/GOOD, Kanae Minobe,
Riria Nunokawa, Tsubakiko Harumiya, Toe Kurokami, LCSC's Great Days, Iwaihime,
Extend IH_13 -- and they line up with 誠也の部屋's 11-item chart.  The four
identical 鹿神姫 cards are the BAD/GOOD branch re-entries.

話 layer
--------
No 話 marker exists anywhere: the pools are pure text, there is no scene table
and no asset-name string (verified: 0 pure-ASCII strings in 2.m's pool), and
`sys/vo/bg` live in CRI `cpk` archives.  So 話 are a *lexical cohesion*
segmentation (TextTiling-style: character-bigram cosine between adjacent
windows, deepest minima first, minimum spacing), snapped onto the nearest short
narration line so a 話 opens on a scene-setting sentence.  Titles stay factual
(`第 N 話`); the md lists each 話's opening line and line span.

Nothing is rewritten: every body record is copied verbatim in the original
order, `part` / `section` markers are inserted around them.
"""
from __future__ import annotations

import json
import math
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_iwai_lzss import decode_blob  # noqa: E402
from emit import stats, write_book  # noqa: E402
from extract_iwaihime import BASE, SRC, block_raw_lines, clean, parse_blocks  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
OLD = DATA / "nitro_records" / "037-Iwaihime.json"
NEW_ROOT = "037-Iwaihime-tree"
BODY = {"speech", "narration", "text", "choice"}

# The 6 cards the old extractor turned into `part` records -- kept identical so
# the body record list stays byte-for-byte the same as the old extraction.
OLD_PARTS = {"咒姬", "幻姬", "歌姬", "痕姬", "祝姬", "结姬"}

# Title cards, in pool order (the pool is a single linear script, so order ==
# story order).  The first six were turned into `part` records by the old
# extractor; the other nine stayed body lines and keep their text verbatim.
CARDS: list[tuple[str, str]] = [
    ("咒姬", "第一章　咒姬"),
    ("幻姬", "第二章　幻姬"),
    ("歌姬", "第三章　歌姬"),
    ("痕姬", "第四章　痕姬"),
    ("鹿神姬", "第五章　鹿神姬　其之一"),
    ("鹿神姬", "第五章　鹿神姬　其之二"),
    ("鹿神姬", "第五章　鹿神姬　其之三"),
    ("鹿神姬", "第五章　鹿神姬　其之四"),
    ("美浓部 鼎", "第六章　美浓部鼎"),
    ("布川 莉里杏", "第七章　布川莉里杏"),
    ("春宫 椿子", "第八章　春宫椿子"),
    ("黑神 十重", "第九章　黑神十重"),
    ("社仕社‧美好的一天", "第十章　社仕社的美好一天"),
    ("祝姬", "第十一章　祝姬　TRUE END"),
    ("结姬", "第十二章　结姬"),
]


def bigrams(text: str) -> Counter:
    s = "".join(c for c in text
                if "\u4e00" <= c <= "\u9fff" or "\u3040" <= c <= "\u30ff")
    return Counter(s[i:i + 2] for i in range(len(s) - 1))


def cosine(a: Counter, b: Counter) -> float:
    if not a or not b:
        return 0.0
    num = sum(v * b.get(k, 0) for k, v in a.items())
    den = (math.sqrt(sum(v * v for v in a.values()))
           * math.sqrt(sum(v * v for v in b.values())))
    return num / den if den else 0.0


def similarity_profile(lines: list[str], win: int = 70, step: int = 10) -> dict[int, float]:
    """cosine(bigram window before p, window after p) sampled every `step` lines."""
    n = len(lines)
    grams = [bigrams(t) for t in lines]
    prof: dict[int, float] = {}
    left = Counter()
    right = Counter()
    for p in range(win, n - win + 1, step):
        left = Counter()
        for g in grams[p - win:p]:
            left.update(g)
        right = Counter()
        for g in grams[p:p + win]:
            right.update(g)
        prof[p] = cosine(left, right)
    return prof


def cut_points(prof: dict[int, float], n: int, want: int,
               min_len: int = 190) -> list[int]:
    """Balanced recursive split: always halve the largest segment at its
    lowest-similarity point, so every 話 carries comparable weight."""
    segs = [(0, n)]
    while len(segs) < want:
        i = max(range(len(segs)), key=lambda j: segs[j][1] - segs[j][0])
        a, b = segs[i]
        if b - a < 2 * min_len:
            break
        cand = [p for p in prof if a + min_len <= p <= b - min_len]
        if not cand:
            break
        p = min(cand, key=lambda q: prof[q])
        segs[i:i + 1] = [(a, p), (p, b)]
    return sorted(p for p, _ in segs[1:])


CJK = __import__("re").compile(r"[\u4e00-\u9fff]")


def snap(lines: list[str], kinds: list[str], p: int, span: int = 45) -> int:
    """Move the cut onto the nearest short *narration* line that carries words
    (a scene-setting sentence), so a 話 does not open on 「……」 debris."""
    best, best_d = p, span + 1
    for i in range(max(0, p - span), min(len(lines), p + span + 1)):
        t = lines[i]
        if kinds[i] == "narration" and 8 <= len(t) <= 34 and CJK.search(t):
            d = abs(i - p)
            if d < best_d:
                best, best_d = i, d
    return best


def pool_and_records():
    """Return (pool, records, rec_pool, markers).

    pool       every pooled string, positionally (so pool index == list index)
    records    body records exactly as `extract_iwaihime.py` emits them
    rec_pool   pool index behind each body record
    markers    {pool index: index into `records`} for every title card
    """
    raw = open(str(Path(BASE) / SRC.replace("/", "\\")), "rb").read()
    _, data, _ = decode_blob(raw)
    blocks = parse_blocks(data)
    pool: list[str] = []
    records: list[dict] = []
    rec_pool: list[int] = []
    markers: dict[int, int] = {}
    names: list[str] = []
    speaker = ""
    for bi, (base, end, ent) in enumerate(blocks):
        in_name_table = bi == 0
        for raws in block_raw_lines(data, base, end, ent):
            idx = len(pool)
            s = clean(raws)
            pool.append(s or "")
            if s is None:
                continue
            if s.startswith("【") and s.endswith("】"):
                nm = s[1:-1]
                if in_name_table:
                    if nm not in names:
                        names.append(nm)
                    continue
                speaker = nm
                if nm not in names:
                    names.append(nm)
                continue
            if in_name_table:
                in_name_table = False
            if s in OLD_PARTS:
                markers[idx] = len(records)      # a `part` used to sit here
                speaker = ""
                continue
            if s.startswith("「"):
                records.append({"kind": "speech" if speaker else "text",
                                "speaker": speaker, "text": s})
            else:
                records.append({"kind": "narration", "speaker": "", "text": s})
            rec_pool.append(idx)
    return pool, records, rec_pool, markers


def main() -> None:
    old = json.loads(OLD.read_text(encoding="utf-8"))
    old_body = [r for r in old["records"] if r["kind"] in BODY]

    pool, records, rec_pool, markers = pool_and_records()
    assert len(records) == len(old_body), (len(records), len(old_body))
    for a, b in zip(records, old_body):
        assert a["kind"] == b["kind"] and a["text"] == b["text"], (a, b)
    print(f"re-extracted body == old record: {len(records)} 段")

    pool_to_rec = {pidx: i for i, pidx in enumerate(rec_pool)}
    found: list[tuple[int, str]] = []          # (pool index, title)
    want = list(CARDS)
    for i, text in enumerate(pool):
        if not want:
            break
        if text == want[0][0]:
            found.append((i, want[0][1]))
            want.pop(0)
    if want:
        raise SystemExit(f"missing title cards: {[t for t, _ in want]}")
    anchors: list[tuple[int, str]] = []
    for idx, title in found:
        if idx in markers:
            anchors.append((markers[idx], title))
        elif idx in pool_to_rec:
            anchors.append((pool_to_rec[idx], title))
        else:
            raise SystemExit(f"card {idx} ({pool[idx]!r}) has no record")
    anchors.sort()
    assert len({p for p, _ in anchors}) == len(CARDS), "duplicate anchors"
    print("chapter anchors (record index):", [p for p, _ in anchors])

    chapters: list[tuple[str, list[dict], list[str], list[str]]] = []
    for k, (pos, title) in enumerate(anchors):
        end = anchors[k + 1][0] if k + 1 < len(anchors) else len(records)
        recs = records[pos:end]
        chapters.append((title, recs,
                         [r["text"] for r in recs],
                         [r["kind"] for r in recs]))
    if anchors[0][0] > 0:
        recs = records[:anchors[0][0]]
        chapters.insert(0, ("序　开场", recs, [r["text"] for r in recs],
                            [r["kind"] for r in recs]))

    out: list[dict] = []
    report: list[tuple[str, int, int, list[tuple[int, int, str]]]] = []
    for title, recs, lines, kinds in chapters:
        out.append({"kind": "part", "speaker": "", "text": title})
        n = len(lines)
        want = max(1, round(n / 430))
        if want == 1:
            cuts: list[int] = []
        else:
            prof = similarity_profile(lines)
            cuts = [snap(lines, kinds, c) for c in cut_points(prof, n, want)]
        bounds = [0] + sorted({c for c in cuts if 0 < c < n}) + [n]
        spans: list[tuple[int, int, str]] = []
        for j in range(len(bounds) - 1):
            a, b = bounds[j], bounds[j + 1]
            if a >= b:
                continue
            out.append({"kind": "section", "speaker": "", "text": f"第 {j + 1} 話"})
            out.extend(recs[a:b])
            first = next((t for t in lines[a:b] if len(t) >= 6), lines[a])
            spans.append((a, b, first[:26]))
        report.append((title, n, len(spans), spans))

    body_out = [r for r in out if r["kind"] in BODY]
    st_old, st_new = stats(old_body), stats(body_out)
    print(f"parts={sum(1 for r in out if r['kind'] == 'part')} "
          f"sections={sum(1 for r in out if r['kind'] == 'section')}")
    print(f"body old {st_old['records']} 段 / {st_old['chars']} 字")
    print(f"body new {st_new['records']} 段 / {st_new['chars']} 字")
    print(f"diff records={st_new['records'] - st_old['records']} "
          f"chars={st_new['chars'] - st_old['chars']}")
    if st_new != st_old:
        raise SystemExit("body changed -- refusing to write")
    for title, n, k, spans in report:
        print(f"  {title:<22} {n:6d} 段  {k:2d} 話")
        for j, (a, b, first) in enumerate(spans, 1):
            print(f"      第{j:2d}話 [{a:5d},{b:5d}) {first}")
    if "--write" in sys.argv:
        write_book(
            root=NEW_ROOT,
            records=out,
            file=old.get("file", ""),
            codec=old.get("codec", ""),
            engine=old.get("engine", ""),
            tag=old.get("tag"),
            title="祝姬",
            note=("结构重排本：正文与原记录逐字相同（20644 段/436389 字，diff=0），"
                  "只插入 part/section。章依据 .m 字符串池里的 15 张标题卡"
                  "（日文 0.m 带读音，2.m 同索引对照，sn.bin 标签表互证）；"
                  "話 无引擎标记，按相邻窗口汉字 bigram 语义相似度（TextTiling 式）"
                  "切分并吸附到最近的短叙述句，详见 data/剧情结构_037-Iwaihime.md。"),
        )


if __name__ == "__main__":
    main()
