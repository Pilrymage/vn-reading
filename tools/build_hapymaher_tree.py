#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""026-Hapymaher: flat record -> tree book (`026-Hapymaher-tree.json`).

The flat record already carries one `section` per `.ps3`, so restructuring is a
**block permutation**: no text is re-extracted or re-encoded, and conservation is
checked record-for-record (multiset of kind/speaker/text, plus per-file order).

Structure evidence:

* the 151 `mai/sc/*.ps3` names encode the layout themselves:
  ``sky`` 64 (= 共通線), ``sir`` 26 (= 幕間/インタールード), ``szal`` (有栖),
  ``szke`` (景子), ``szma`` (舞亜), ``szsa`` (咲), ``szya`` (弥生) + ``*ep`` 后日谈.
  Route letters are confirmed by speaker counts per family: szal→有栖 366,
  szke→景子 851, szma→舞亜 118, szsa→咲 489, szya→弥生 704.
* the common line's own chapter titles sit in-file: 第１話〜第７話, plus the
  dream-side twin labels 第３巣 / 第５巣 / 第８巣 -- the 夢/現 double layer is
  chapter-level (話 = 現, 巣 = 夢), not a separate route.
* 幕間 file numbers point at the chapter they follow: sir02xx / 03xx / 04xx /
  06xx = インタールード１〜４ after 第２・３・４・６話; within an interlude the
  ``a/b/c/e`` tails are per-heroine variants of the same scene
  (sir0310a「有栖だった」/ b「咲だった」/ c「部長」/ e「思い浮かぶ顔は無かった」),
  so they are printed in sequence behind a fork banner.

Usage::

    python build_hapymaher_tree.py            # verify + summary
    python build_hapymaher_tree.py --dump     # print the book skeleton
    python build_hapymaher_tree.py --write    # write the -tree record
    python build_hapymaher_tree.py --struct   # append evidence to struct_kk.json
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from emit import write_book  # noqa: E402

ROOT = "026-Hapymaher"
TREE = f"{ROOT}-tree"
DATA = Path(__file__).resolve().parent.parent / "data"
REC = DATA / "nitro_records" / f"{ROOT}.json"
STRUCT = DATA / "engine_trials" / "struct_kk.json"
SC = Path(r"F:\Galgame\_extract\026-Hapymaher\ハピメア\mai\sc")
TEXT_KINDS = {"speech", "narration", "choice", "text"}

# the flat record's part headers, in file order, and the prefix each one owns
FLAT_PARTS = [
    ("共通線", ("sky",)),
    ("有栖", ("szal",)),
    ("ルートK", ("szke",)),
    ("ルートM", ("szma",)),
    ("咲ルート", ("szsa",)),
    ("弥生ルート", ("szya",)),
    ("幕間", ("sir",)),
    ("デモ", ("autodemo",)),
    ("デモ", ("cdemo",)),
]

PART_DEFS = [
    {"title": "第一部　共通線（sky01〜sky07620・64 場／第１話〜第７話）",
     "note": "章标题取自脚本内的 第Ｎ話 見出し；第Ｎ巣 是同一章的「夢側」表题",
     "prefixes": ["sky"]},
    {"title": "第二部　幕間　インタールード１〜４（sir 26 場）",
     "note": "sir02xx/03xx/04xx/06xx 接在第２・３・４・６話之后；a/b/c/e 是同一幕的"
             "按女主角变体（本树照游戏分组独立成部，未插进各章之间）",
     "prefixes": ["sir"]},
    {"title": "第三部　弥生・Ｂ・ルートウィッジ（szya 13 場）",
     "note": "脚本前缀 Y＝弥生（本线 704 处点名）；szya13 含エンドロール与后日谈 szyaep",
     "prefixes": ["szya"]},
    {"title": "第四部　平坂景子ルート（szke 16 場）",
     "note": "脚本前缀 K＝景子（851 处点名）",
     "prefixes": ["szke"]},
    {"title": "第五部　蓮乃咲ルート（szsa＋szsaep 17 場）",
     "note": "szsa16 收本编，szsaep／szsaep2 是后日谈",
     "prefixes": ["szsa"]},
    {"title": "第六部　舞亜ルート（szma 1 場）",
     "note": "脚本前缀 M＝舞亜（118 处点名）；本线只有一场，含エンドロール",
     "prefixes": ["szma"]},
    {"title": "第七部　鳥海有栖ルート（szal 12 場・ＴＲＵＥ）",
     "note": "有栖 ＴＲＵＥ ＥＮＤ 需先通其它线（攻略）；故排在最后",
     "prefixes": ["szal"]},
    {"title": "第八部　デモ／その他（autodemo・cdemo）",
     "note": "本编外的オートデモ",
     "prefixes": ["autodemo", "cdemo"]},
]

FORK_TEXT = {
    "sir0200": "▸ インタールード１（第２話の後）。a/b 结尾是同一幕的两种收束",
    "sir0210a": "▸ 分歧点：sir0210a ／ b ／ c ／ e（同一幕的按女主角变体）",
    "sir0300a": "▸ インタールード２（第３話の後）",
    "sir0310a": ("▸ 分歧点：sir0310a 有栖 ／ b 咲 ／ c 部長（弥生） ／ e 誰も"
                 "思い浮かばない　—　按当时好感度择一"),
    "sir0401": "▸ インタールード３（第４話の後）",
    "sir0410a": ("▸ 分歧点：sir0410a〜e（掴んだ鍵が違う＝女主角ごとの五変体。"
                 "ハート型／ステンレス／鉄色／ギターケース／蹴る）"),
    "sir0610a": "▸ インタールード４（第６話の後・クリスマス）",
    "autodemo": "▸ オートデモ（本編外）",
    "cdemo": "▸ オートデモ（本編外）",
}


def file_stems() -> dict[str, list[str]]:
    stems = sorted(p.stem for p in SC.glob("*.ps3"))
    groups = {pref: [s for s in stems if s.startswith(pref)]
              for pref in ("sky", "sir", "szal", "szke", "szma", "szsa", "szya")}
    groups["autodemo"] = [s for s in stems if s == "autodemo"]
    groups["cdemo"] = [s for s in stems if s == "cdemo"]
    return groups


def split_blocks(recs: list[dict], groups: dict[str, list[str]]) -> list[dict]:
    """Split the flat record into per-file blocks, walking the flat part headers
    and each group's expected file order."""
    blocks: list[dict] = []
    expect: list[str] = []
    prefix: str | None = None
    idx = 0
    npart = 0
    for r in recs:
        if r["kind"] == "part":
            label, prefixes = FLAT_PARTS[npart]
            if label not in r["text"]:
                raise SystemExit(f"unexpected flat part: {r['text']}")
            prefix = prefixes[0]
            expect = groups[prefix]
            idx = 0
            npart += 1
            continue
        if r["kind"] == "section" and idx < len(expect) and r["text"] == expect[idx]:
            blocks.append({"file": expect[idx], "prefix": prefix, "recs": [],
                           "inner": []})
            idx += 1
            continue
        if blocks:
            if r["kind"] == "section":
                blocks[-1]["inner"].append(r)
            else:
                blocks[-1]["recs"].append(r)
    if npart != len(FLAT_PARTS):
        raise SystemExit(f"flat parts: saw {npart}, expected {len(FLAT_PARTS)}")
    return blocks


def assemble() -> tuple[list[dict], dict]:
    flat = json.loads(REC.read_text(encoding="utf-8"))
    body = [r for r in flat["records"] if r["kind"] not in ("part", "section")]
    groups = file_stems()
    blocks = split_blocks(flat["records"], groups)
    total = sum(len(v) for v in groups.values())
    if len(blocks) != total:
        raise SystemExit(f"block split: {len(blocks)} != {total}")
    if len({b["file"] for b in blocks}) != total:
        raise SystemExit("a file block was split twice")

    out: list[dict] = []
    plan: list[dict] = []
    runs: list[tuple[str, int, int]] = []
    nbody = [0]
    for pd in PART_DEFS:
        mine = [b for b in blocks if b["prefix"] in pd["prefixes"]]
        if not mine:
            continue
        out.append({"kind": "part", "speaker": "", "text": pd["title"]})
        e = {"part": pd["title"], "note": pd["note"], "prefixes": pd["prefixes"],
             "files": [], "records": 0, "chars": 0}
        plan.append(e)
        for b in mine:
            if b["file"] in FORK_TEXT:
                out.append({"kind": "section", "speaker": "",
                            "text": FORK_TEXT[b["file"]]})
                e["files"].append({"file": b["file"], "section": "fork"})
            out.append({"kind": "section", "speaker": "", "text": b["file"]})
            out.extend(b["inner"])
            runs.append((b["file"], nbody[0], len(b["recs"])))
            nbody[0] += len(b["recs"])
            out.extend(b["recs"])
            ch = sum(len(r["text"]) for r in b["recs"] if r["kind"] in TEXT_KINDS)
            e["files"].append({"file": b["file"], "records": len(b["recs"]),
                               "chars": ch,
                               "inner": [r["text"] for r in b["inner"]]})
            e["records"] += len(b["recs"])
            e["chars"] += ch
    return out, {"plan": plan, "blocks": blocks, "body": body, "groups": groups,
                 "runs": runs}


def verify(records: list[dict], info: dict) -> dict:
    body = info["body"]
    new = [r for r in records if r["kind"] in TEXT_KINDS]
    old_chars = sum(len(r["text"]) for r in body)
    new_chars = sum(len(r["text"]) for r in new)
    same = (Counter((r["kind"], r["speaker"], r["text"]) for r in new)
            == Counter((r["kind"], r["speaker"], r["text"]) for r in body))
    by_file = {b["file"]: b["recs"] for b in info["blocks"]}
    order_ok = all(new[s:s + n] == by_file[f] for f, s, n in info["runs"])
    files = [b["file"] for b in info["blocks"]]
    return {
        "old_records": len(body), "new_records": len(new),
        "old_chars": old_chars, "new_chars": new_chars,
        "char_diff": new_chars - old_chars,
        "multiset_identical": same,
        "per_file_order_ok": order_ok,
        "files": len(files), "unique_files": len(set(files)),
        "parts": sum(1 for r in records if r["kind"] == "part"),
        "sections": sum(1 for r in records if r["kind"] == "section"),
    }


def main() -> None:
    records, info = assemble()
    rep = verify(records, info)
    if "--dump" in sys.argv:
        for r in records:
            if r["kind"] in ("part", "section"):
                print(("PART " if r["kind"] == "part" else "  sec ") + r["text"])
        return
    print(f"原书  {rep['old_records']} 段 / {rep['old_chars']} 字")
    print(f"新书  {rep['new_records']} 段 / {rep['new_chars']} 字   差 "
          f"{rep['char_diff']:+d} 字")
    print(f"多重集一致 {rep['multiset_identical']}   每文件块内序一致 "
          f"{rep['per_file_order_ok']}")
    print(f"文件块 {rep['files']}（去重 {rep['unique_files']}）   "
          f"part {rep['parts']}  section {rep['sections']}")
    print()
    print(f"{'部':<46}{'场':>4}{'段':>7}{'字':>10}")
    tot = [0, 0, 0]
    for e in info["plan"]:
        n = len([f for f in e["files"] if f.get("records") is not None
                 and f.get("section") != "fork"])
        print(f"{e['part'][:46]:<46}{n:>4}{e['records']:>7}{e['chars']:>10}")
        tot[0] += n
        tot[1] += e["records"]
        tot[2] += e["chars"]
    print(f"{'合计':<46}{tot[0]:>4}{tot[1]:>7}{tot[2]:>10}")

    if "--write" in sys.argv:
        if (not rep["multiset_identical"] or rep["char_diff"]
                or not rep["per_file_order_ok"]):
            raise SystemExit("conservation failed, refusing to write")
        p = write_book(
            root=TREE, records=records, file="mai/sc/*.ps3 (151 files)",
            codec="cp932", engine="cmvs-cpz5", tag="生肉",
            note=("树状重排（正文零改写，逐文件块搬移）：CPZ5/CMVS 的 151 个 "
                  "mai/sc/*.ps3 按文件名前缀分线 —— sky 64 场＝共通線（第１〜７話，"
                  "第Ｎ巣 是夢側表题）、sir 26 场＝幕間 インタールード１〜４、"
                  "szal 有栖／szke 景子／szma 舞亜／szsa 咲／szya 弥生。"
                  "部顺序按攻略推荐（弥生→景子→咲→舞亜→有栖 TRUE 最后）。"
                  "原文里夹着汉化补丁塞进 CP932 的有损中文块（如「但是。」"
                  "「糟了ー！？」），抽取时已按整块中文丢弃大部分，残留短句原样保留，"
                  "不计为翻译。"),
        )
        print(f"written {p}")

    if "--struct" in sys.argv:
        payload = json.loads(STRUCT.read_text(encoding="utf-8")) if STRUCT.exists() else {}
        payload["026-Hapymaher"] = {
            "book": ROOT,
            "source_record": str(REC.relative_to(DATA.parent)),
            "tree_record": f"data/nitro_records/{TREE}.json",
            "scripts": rep["files"],
            "parts": info["plan"],
            "conservation": rep,
            "structure": {
                "file_prefixes": {k: len(v) for k, v in info["groups"].items()},
                "chapters": {
                    "第１話": "sky01", "第２話": "sky021", "第３話": "sky031",
                    "第４話": "sky041", "第５話": "sky051",
                    "第６話": "sky0601 / sky06110（两个标题）", "第７話": "sky07100",
                },
                "dream_layer": "第Ｎ巣 标题（第３巣/第５巣/第８巣）是本编的夢側同章；"
                               "说话人 透／とおる、有栖／有子 的切换是同一层机制",
                "interludes": {"sir02xx": "インタールード１（第２話後）",
                               "sir03xx": "インタールード２（第３話後）",
                               "sir04xx": "インタールード３（第４話後）",
                               "sir06xx": "インタールード４（第６話後）"},
            },
            "open_questions": [
                "幕間 的插入点：文件名 02/03/04/06 指向第２・３・４・６話之后，但游戏把它"
                "单独放在 sir 组；本树照游戏分组独立成第二部，没有插进各章之间"
                "（插进去只需移动 section，正文不动）。",
                "sir0310a〜e / sir0410a〜e 是同一幕的按女主角变体；哪个变体对应哪条线"
                "只读出有栖/咲/弥生 三例，景子・舞亜 未定。",
                "有栖线的 TRUE／NORMAL 分岐在文件层看不到（szal01 与 szal01b 是同一开场"
                "的两版，后段 szal09/szal10 内部分岔），未实机核对。",
                "残留中文：部分记录是汉化补丁的有损中文（如「但是。」「哭了。」），"
                "已在 note 里声明，按「正文一字不删」保留。",
                "部顺序用攻略推荐（弥生→景子→咲→舞亜→有栖），不是文件前缀字母序。",
            ],
        }
        STRUCT.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                          encoding="utf-8")
        print(f"written {STRUCT}")


if __name__ == "__main__":
    main()
