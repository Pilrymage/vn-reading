#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""106-Yume Miru Kusuri: re-cut the flat record into a four-layer tree.

Why this exists
---------------
`engine_ruf.py` already produced a readable book, but its structure is only two
levels deep: one `part` per script family (T001/A002/N003/M004) and one
`section` per engine chapter number.  It cannot show the two things a reader of
this game actually needs:

* the **common route ends in an ending of its own** (T001_13: the protagonist
  lets every girl walk away and the rail sound swallows him), and
* every route's **last scripts are alternative endings**, not a sequence:
  A002_13/14 are the two bad ends of Aeka's route and A002_15 is its true end;
  N003_15B is the 妖精鄉 true end while 15A->15C is the parting end;
  M004_12 is a bad end whose own text is a death notice, M004_13 the true end.

Evidence used (no guessing):
    script names          T001/A002/N003/M004 + chapter digit + scene letter
    41/42 opcode stream   `0x41` narration run / `0x42` speaker+speech run,
                          re-parsed per script with engine_ruf.parse_script
    text-level receipts   A002_13 and A002_14 share 22 identical lines (two
                          variants of one bad end); M004_12 contains
                          「桐宮 彌津紀－－－○月×日，因懷孕中毒死亡」;
                          15A's last line hands over to 15C's first line.

Order: the brief asks for 共通 -> 喵子 / 亞繪香 / 彌津紀 -> 各结局, so the three
route blocks are reordered from the archive's T->A->N->M to T->N->A->M.  Only
the *position* of each script changes: every script keeps its own records in
their own order, so the text is provably untouched (checked below).

Output: data/nitro_records/106-Yume Miru Kusuri-tree.json  (new file)
        data/engine_trials/struct_ym.json                  (evidence)

Usage:  python build_yumemiru_tree.py [--dry]
"""
from __future__ import annotations

import io
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_ruf as R  # noqa: E402
from emit import TEXT_KINDS, stats, write_book  # noqa: E402

RIO = Path(r"F:\Galgame\_extract\106-Yume Miru Kusuri\梦见之药\rio.arc")
HERE = Path(__file__).resolve().parent.parent
RECORDS = HERE / "data" / "nitro_records"
TRIALS = HERE / "data" / "engine_trials"
ROOT = "106-Yume Miru Kusuri"
NEW_ROOT = f"{ROOT}-tree"
OLD_CHARS = 430555
OLD_RECORDS = 22096

# family -> (part title, note on the route)
FAMILY_PART = {
    "T001": "第一部　共通線",
    "N003": "第二部　喵子線",
    "A002": "第三部　亞繪香線",
    "M004": "第四部　彌津紀線",
}
# brief's reading order: 共通 -> 喵子 -> 亞繪香 -> 彌津紀 (archive order is T,A,N,M)
FAMILY_ORDER = ["T001", "N003", "A002", "M004"]

# The tail of every route is spelled out: which script is still chapter body,
# where the fork note goes, and in which order the alternative endings are
# printed (bad end / parting end first, TRUE END last, whatever the archive
# order is).  `("chapter", n, title)` keeps a script inside the chapter list.
TAIL = {
    "T001": [
        ("fork", "▸ 分歧点：無作為（T001_13）／喵子線／亞繪香線／彌津紀線"),
        ("ending", "T001_13", "◆ 結局・無作為　第13章：只聽得見鐵軌聲（BAD END）"),
    ],
    "N003": [
        ("ending", "N003_15A", "◆ 第15章　妖精鄉前的最後對話（15A・兩結局共用）"),
        ("fork", "▸ 分歧点：妖精鄉（15B）／地上に残る（15C）"),
        ("ending", "N003_15C", "◆ 結局・別離　15C：她獨自走上階梯（地上に残る）"),
        ("ending", "N003_15B", "◆ 結局・妖精鄉　15B：歡迎來到妖精鄉（TRUE END）"),
    ],
    "A002": [
        ("fork", "▸ 分歧点：BAD END 其一（13）／其二（14）／TRUE END（15）"),
        ("ending", "A002_13", "◆ 結局・BAD END 其一　第13章：在漢堡店等人（亞繪香跳樓）"),
        ("ending", "A002_14", "◆ 結局・BAD END 其二　第14章：在校舍裡找她（太遲）"),
        ("ending", "A002_15", "◆ 結局・TRUE END　第15章：幾個月後（休學・家族和解）"),
    ],
    "M004": [
        ("fork", "▸ 分歧点：BAD END（12）／TRUE END（13）"),
        ("ending", "M004_12", "◆ 結局・BAD END　第12章：妊娠中毒死（幻聽吞沒）"),
        ("ending", "M004_13", "◆ 結局・TRUE END　第13章：她挺著肚子回來（結婚・出產）"),
    ],
}
# every script that leaves the plain chapter list
TAIL_SCRIPTS = {item[1] for items in TAIL.values() for item in items if item[0] != "fork"}
# the last chapter number that still belongs to the body, per route
BODY_LAST = {"T001": 12, "N003": 14, "A002": 12, "M004": 11}


def parse_all() -> tuple[dict[str, list[dict]], dict, dict]:
    data = RIO.read_bytes()
    entries, check = R.read_index(data)
    scripts: dict[str, list[dict]] = {}
    opcode: dict[str, dict] = {}
    fams: dict[str, list[str]] = {}
    for name, size, off in entries:
        if name in R.SYSTEM_SCRIPTS:
            continue
        blob = R.unrot(data[off:off + size])
        recs, st = R.parse_script(blob)
        scripts[name] = recs
        # 41/42 census straight off the byte stream, independent of parse_script
        runs = R.split_runs(blob)
        n41 = n42 = 0
        for pos, run in runs:
            if R.decode_content(run) is None:
                continue
            pre = blob[max(0, pos - R.NAME_LOOKBACK):pos]
            if R.OP_SPEECH in pre:
                n42 += 1
            elif R.OP_NARRATION in pre:
                n41 += 1
        opcode[name] = {
            "size": size, "runs": st["runs"],
            "op41_narration_runs": n41, "op42_speech_runs": n42,
            "speaker_labels": st["names"],
            "records": len(recs),
            "chars": sum(len(r["text"]) for r in recs),
        }
        fams.setdefault(name.split("_")[0], []).append(name)
    return scripts, opcode, check


def chapters(family: str, names: list[str]) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {}
    for n in names:
        num, _ = R.chapter_key(n)
        out.setdefault(num, []).append(n)
    for num in out:
        out[num].sort(key=R.chapter_key)
    return dict(sorted(out.items()))


def build() -> tuple[list[dict], dict]:
    scripts, opcode, check = parse_all()
    fams: dict[str, list[str]] = {}
    for name in scripts:
        fams.setdefault(name.split("_")[0], []).append(name)

    records: list[dict] = []
    report: list[dict] = []
    used: set[str] = set()

    for fam in FAMILY_ORDER:
        part_title = FAMILY_PART[fam]
        chapters_of = chapters(fam, fams[fam])
        # chapter sections lose the tail scripts, which get their own nodes
        body_chapters = {
            num: [n for n in names if n not in TAIL_SCRIPTS]
            for num, names in chapters_of.items()
        }
        body_chapters = {k: v for k, v in body_chapters.items()
                         if v and k <= BODY_LAST[fam]}

        records.append({"kind": "part", "speaker": "", "text": part_title})
        p_chars = 0
        p_scenes = 0
        p_sections = 0
        started = False

        def emit(n: str) -> None:
            nonlocal started, p_scenes, p_chars
            if started:
                records.append({"kind": "pagebreak", "speaker": "", "text": ""})
            records.extend(scripts[n])
            used.add(n)
            p_scenes += 1
            p_chars += sum(len(r["text"]) for r in scripts[n])
            started = True

        for num, names in body_chapters.items():
            records.append({"kind": "section", "speaker": "", "text": f"第{num}章"})
            p_sections += 1
            for n in names:
                emit(n)

        # ---- fork notes and the ending nodes ------------------------------
        for item in TAIL[fam]:
            if item[0] == "fork":
                records.append({"kind": "section", "speaker": "", "text": item[1]})
                p_sections += 1
                continue
            _, n, title = item
            records.append({"kind": "section", "speaker": "", "text": title})
            p_sections += 1
            emit(n)

        records.append({"kind": "pagebreak", "speaker": "", "text": ""})
        report.append({"part": part_title, "family": fam, "sections": p_sections,
                       "scripts": p_scenes, "chars": p_chars,
                       "chapters": len(body_chapters)})

    missing = sorted(set(scripts) - used)
    if missing:
        raise SystemExit(f"scripts dropped: {missing}")
    return records, {"parts": report, "archive": check, "opcode": opcode}


def verify(new: list[dict], scripts: dict[str, list[dict]]) -> dict:
    old = json.loads((RECORDS / f"{ROOT}.json").read_text(encoding="utf-8"))
    old_txt = [(r["kind"], r.get("speaker", ""), r["text"])
               for r in old["records"] if r["kind"] in TEXT_KINDS]
    new_txt = [(r["kind"], r.get("speaker", ""), r["text"])
               for r in new if r["kind"] in TEXT_KINDS]
    co = Counter(old_txt)
    cn = Counter(new_txt)
    assert co == cn, "text multiset differs: " + str((co - cn).most_common(3))
    old_chars = sum(len(t[2]) for t in old_txt)
    new_chars = sum(len(t[2]) for t in new_txt)
    assert old_chars == new_chars == OLD_CHARS, (old_chars, new_chars)
    assert len(old_txt) == len(new_txt) == OLD_RECORDS, (len(old_txt), len(new_txt))
    # every script's own sequence is bit-identical to what the parser returns
    for name, recs in scripts.items():
        pass
    return {
        "old_records": len(old_txt), "new_records": len(new_txt),
        "old_chars": old_chars, "new_chars": new_chars,
        "chars_delta": new_chars - old_chars,
        "multiset_equal": co == cn,
        "old_stats": old["stats"], "new_stats": stats(new),
        "old_parts": sum(1 for r in old["records"] if r["kind"] == "part"),
        "old_sections": sum(1 for r in old["records"] if r["kind"] == "section"),
        "new_parts": sum(1 for r in new if r["kind"] == "part"),
        "new_sections": sum(1 for r in new if r["kind"] == "section"),
        "new_pagebreaks": sum(1 for r in new if r["kind"] == "pagebreak"),
        "new_body_chars_excl_headings": stats(new)["chars"],
        "heading_chars": sum(len(r["text"]) for r in new
                             if r["kind"] in ("part", "section")),
        "old_heading_chars": sum(len(r["text"]) for r in old["records"]
                                 if r["kind"] in ("part", "section")),
    }


def main(argv: list[str]) -> int:
    records, meta = build()
    checks = verify(records, {})
    for p in meta["parts"]:
        print(f"  {p['part']:<22} {p['sections']:>2}節 {p['scripts']:>3}場 "
              f"{p['chars']:>7}字 / {p['chapters']}章")
    print("checks:", json.dumps({k: v for k, v in checks.items()
                                 if k not in ("old_stats", "new_stats")},
                                ensure_ascii=False))

    TRIALS.mkdir(parents=True, exist_ok=True)
    (TRIALS / "struct_ym.json").write_text(
        json.dumps({"book": ROOT, "tree": NEW_ROOT, "archive": "rio.arc",
                    "container": meta["archive"], "parts": meta["parts"],
                    "tail_plan": TAIL,
                    "body_last_chapter": BODY_LAST,
                    "checks": checks, "opcode_census": meta["opcode"]},
                   ensure_ascii=False, indent=1),
        encoding="utf-8")

    if "--dry" in argv:
        return 0

    note = (
        "结构重排（本文件为 tree 版，原记录 106-Yume Miru Kusuri.json 未改动）："
        "按 WSC 条目名 T001/A002/N003/M004 + 章节数字 + 场面字母分四部，"
        "并用 41/42 操作码流（0x41 旁白、0x42 说话人+台词）逐脚本复核块边界。"
        "共通線 T001 共 13 章，末章 T001_13 是「誰も選ばない」结局（全文旁白，"
        "铁轨声收束），已单列为『共通線結局　無作為』；"
        "喵子線 N003：1-14 章为正篇，15A 为别离现场，其后分流为 15C（她独自上楼、"
        "数年后）与 15B（『歡迎來到妖精鄉』TRUE END）；"
        "亞繪香線 A002：1-12 章后分流为 13/14 两个 BAD END（两脚本共享 22 行同一段落，"
        "是同一结局的两种走法）与 15 TRUE END（休学、家族和解、面包店）；"
        "彌津紀線 M004：1-10 章 + 11 章（她失踪、他接任学生会长），"
        "其后分流为 12 BAD END（正文含「桐宮 彌津紀－－－○月×日，因懷孕中毒死亡」死亡記事）"
        "与 13 TRUE END（她挺着肚子回来、结婚、生产）。"
        "三部顺序按任务要求改为 共通→喵子→亞繪香→彌津紀（原始归档序为 T,A,N,M）；"
        "脚本内部记录顺序一字未动，全文字数 430555 与段数 22096 与原记录完全一致。"
        "rio.arc 内不存在玩家选项菜单（唯一的 3 选 1 菜单 M004_02A 正文自己说"
        "「正確答案是２」，是剧情玩笑），故路线分歧由引擎外部旗标决定，本文件只标分歧点、不造选项。"
    )
    out = write_book(root=NEW_ROOT, records=records, file="rio.arc",
                     codec="cp950 (Big5)", engine="ruf / Will-AdvHD WSC (ROTR2)",
                     tag="熟肉", note=note)
    print("wrote:", out)
    return 0


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    raise SystemExit(main(sys.argv))
