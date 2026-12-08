#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""080-Kira Kira: flat record -> tree book (`080-Kira Kira-tree.json`).

Why this is safe: the flat record was produced by `extract_arc_bgi.build()`, a
deterministic function of `data01000.arc`.  This builder re-runs the *same* loop
per script, asserts the concatenation equals the flat record record-for-record
(kind/speaker/text), and only then uses the per-script slices.  So the tree is a
**permutation of existing records**, never a re-extraction: 字数差异 = 0 by
construction, and any drift aborts the build instead of shipping silently.

Structure evidence (all from the container, nothing guessed):

* `main` has no prose, but its inline string table lists the call targets in
  reference order: `9020`, `1010..1080`, `2010..2230`, `3010..3300`,
  `amain`, `bmain`, `cmain`, `e030` -- three common chapters, three route
  dispatchers, one shared tail.
* `amain` / `bmain` / `cmain` / `dmain` list their scene chains the same way:
  `a010..a180, dmain, a190..a310` / `b010..b360` / `c010..c350` /
  `a410..a490`.
* route letters identified by heroine-name frequency in the scene text:
  a = きらり (1,127 mentions), b = 千絵 (949), c = 樫原 = 紗理奈 (976).
* numbered variants (`2021/2022`, `3041/3042/3043`, ...) are alternative cuts of
  the same slot and are printed in sequence behind a fork marker.  The
  `3121 / 3131 / 3132 / 3122` cluster is *nested*: main's own call list puts
  3131/3132 between 3121 and 3122, i.e. a choice inside a run of two scenes.
* `e020` and `e021` are byte-identical text (4,715 chars each): kept twice, as
  the spec requires, and reported.
* `9020` repeats 1080's live scene line for line: a 回想-mode copy, so appendix.

Usage::

    python build_kirakira_tree.py            # verify + summary
    python build_kirakira_tree.py --dump     # print the book skeleton
    python build_kirakira_tree.py --write    # write the -tree record
    python build_kirakira_tree.py --struct   # write engine_trials/struct_kk.json
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import engine_arc_dsc as D  # noqa: E402
import engine_arc_bgi_text as T  # noqa: E402
from engine_arc_bgi import read_bgi  # noqa: E402
from extract_arc_bgi import clean, is_label  # noqa: E402
from emit import write_book  # noqa: E402

ROOT = "080-Kira Kira"
TREE = f"{ROOT}-tree"
DATA = Path(__file__).resolve().parent.parent / "data"
REC = DATA / "nitro_records" / f"{ROOT}.json"
STRUCT = DATA / "engine_trials" / "struct_kk.json"
ARC = Path(r"F:\Galgame\_extract") / ROOT / "KIRA☆KIRA 煌煌舞台" / "data01000.arc"

TEXT_KINDS = {"speech", "narration", "choice", "text"}
QUOTE_START = re.compile(r"^[\u300c\u300e\uff08(]")
HAN_CHAR = re.compile(r"^[\u4e00-\u9fff]$")
PUNCT = re.compile(r"[、。！？…‥「」『』（）\u3000]")

# ---------------------------------------------------------------------------
# scene order, verbatim from `main`'s inline call list (chapter 1 -> 3)
# ---------------------------------------------------------------------------
CH1 = [("1010", []), ("1020", []), ("1030", []), ("1040", []), ("1050", []),
       ("1060", []), ("1070", []), ("1080", ["live_1080"])]
CH2 = [("2010", []), ("2021", []), ("2022", []), ("2030", []), ("2040", []),
       ("2050", []), ("2060", []), ("2071", []), ("2072", []), ("2080", []),
       ("2090", []), ("2100", []), ("2110", []), ("2121", []), ("2122", []),
       ("2130", []), ("2141", []), ("2142", []), ("2150", []), ("2160", []),
       ("2170", []), ("2180", []), ("2190", []), ("2200", []), ("2210", []),
       ("2220", []), ("2230", ["live_2230", "live_2231"])]
CH3 = [("3010", []), ("3021", []), ("3022", []), ("3030", []), ("3041", []),
       ("3042", []), ("3043", []), ("3050", []), ("3060", []), ("3070", []),
       ("3080", []), ("3090", []), ("3100", []), ("3110", []), ("3121", []),
       ("3131", []), ("3132", []), ("3122", []), ("3140", []), ("3150", []),
       ("e010", []), ("3160", []), ("3170", []), ("3181", []), ("3182", []),
       ("3183", []), ("3190", []), ("3200", []), ("e020", []), ("e021", []),
       ("3210", []), ("3220", []), ("3230", ["live_3230"]), ("3240", []),
       ("3250", []), ("3260", []), ("3270", ["live_3270"]), ("3280", []),
       ("3291", []), ("3292", []), ("3300", [])]

# route scene chains are derived from the arc's own file names (numeric order is
# exactly the order bmain / cmain / amain list them); the only manual insert is
# e040 inside route c, which cmain calls between c130 and c140.
DISPATCHERS = {"main", "amain", "bmain", "cmain", "dmain"}

TITLES = {
    "1010": ("第一部　共通線　第１章（1010〜1080）",
             "章号取自脚本号千位（1xxx/2xxx/3xxx），原作剧本无标题字段"),
    "2010": ("第二部　共通線　第２章（2010〜2230）", ""),
    "3010": ("第三部　共通線　第３章（3010〜3300）",
             "e010 是 main 在 3150 与 3160 之间调用的幕間；e020/e021 是 3200 之后的恩田 END"),
    "b": ("第四部　石動千絵ルート（b 系 36 幕）",
          "脚本字母 b → 千絵（场景正文 949 处点名，b 系最高）"),
    "c": ("第五部　樫原紗理奈ルート（c 系 36 幕）",
          "脚本字母 c → 樫原（＝紗理奈，976 处点名）；e040 由 cmain 在 c130 之后调用"),
    "a": ("第六部　椎野きらりルート（a 系 41 幕・两结局）",
          "amain: a010..a180 →（分岐）dmain=a410..a490 ／ a190..a310"),
    "e030": ("第七部　ノーマルエンド／終幕（e030）",
             "main 在三个路线派发器之后调用；智さん 的收尾场景，判为未进任何线的结局"),
    "app": ("第八部　附録（回想・ギャラリー・デモ）",
            "9020 与 1080 的ライブ场景逐句重复（已核对），是回想用副本；"
            "gallery_*／setupfor*／makerlogo 为 0 段空壳或资源名"),
}

FORK_BEFORE = {
    "2021": "▸ 分歧点：2021 ／ 2022（同一格的两个版本，各进其一）",
    "2071": "▸ 分歧点：2071 ／ 2072",
    "2121": "▸ 分歧点：2121 ／ 2122",
    "2141": "▸ 分歧点：2141 ／ 2142",
    "3021": "▸ 分歧点：3021 ／ 3022",
    "3041": "▸ 分歧点：3041 ／ 3042 ／ 3043（三版本）",
    "3121": ("▸ 分歧点：3121 →（3131 ／ 3132）→ 3122　—　main 的调用表把 3131・3132 "
             "夹在 3121 与 3122 之间，是全线唯一决定结局的选择（「バンドって、"
             "ちょろいですね」／「かえって怖いような気がします」）"),
    "3181": "▸ 分歧点：3181 ／ 3182 ／ 3183（三版本）",
    "3291": "▸ 分歧点：3291 ／ 3292",
    "e020": "▸ 分歧点：恩田 ＥＮＤ（e020 ／ e021 完全同文，正文本就是两份）",
    "e030": "▸ 未进入任何女主角线时的收尾",
    "9020": "▸ 回想モード用：1080 ライブ场景的再掲（与 1080 逐句相同）",
}
ROUTE_FORK = ("▸ 分歧点：きらり線在此分岔　① きらり ＥＮＤ１（a410〜a490：きらり "
              "走上职业之路，广播里的声音）　② きらり ＥＮＤ２　ＴＲＵＥ"
              "（a190〜a310：最后一场演出。攻略称全结局后开放，建议最后读）")
END1_BANNER = "▸ きらり ＥＮＤ１（dmain：a410〜a490）"
END2_BANNER = "▸ きらり ＥＮＤ２　ＴＲＵＥ（a190〜a310）"


def script_records(d: bytes) -> list[dict]:
    """The exact per-script loop of extract_arc_bgi.build()."""
    tbl = T.table_offset(d)
    if not tbl:
        return []
    lines = T.references(d, tbl, T.split_table(d, tbl))
    out: list[dict] = []
    prose = [s for s in lines if not is_label(s.strip())]
    i = 0
    while i < len(prose):
        cur = prose[i].strip()
        nxt = prose[i + 1].strip() if i + 1 < len(prose) else ""
        bare = (1 <= len(cur) <= 12 and not PUNCT.search(cur)
                and not (len(cur) == 1 and not HAN_CHAR.match(cur)))
        if bare and QUOTE_START.match(nxt):
            out.append({"kind": "speech", "speaker": clean(cur), "text": clean(nxt)})
            i += 2
            continue
        if bare:
            i += 1
            continue
        kind = "speech" if QUOTE_START.match(cur) else "narration"
        out.append({"kind": kind, "speaker": "", "text": clean(cur)})
        i += 1
    return out


def load_slices() -> tuple[dict[str, list[dict]], list[dict]]:
    flat = json.loads(REC.read_text(encoding="utf-8"))
    body = [r for r in flat["records"] if r["kind"] not in ("part", "section")]
    tab = read_bgi(ARC)
    per: dict[str, list[dict]] = {}
    stream: list[dict] = []
    for name in sorted(tab, key=lambda n: (int(n) if n.isdigit() else 0, n)):
        try:
            d = D.decompress(tab[name])
        except D.DscError:
            continue
        rs = script_records(d)
        per[name] = rs
        stream.extend(rs)
    if len(stream) != len(body):
        raise SystemExit(f"split failed: {len(stream)} != {len(body)}")
    for i, (a, b) in enumerate(zip(stream, body)):
        if (a["kind"], a["speaker"], a["text"]) != (b["kind"], b["speaker"], b["text"]):
            raise SystemExit(f"split mismatch at {i}: {a!r} vs {b!r}")
    return per, body


def assemble() -> tuple[list[dict], dict]:
    per, body = load_slices()

    def series(prefix: str) -> list[str]:
        return sorted((n for n in per if re.fullmatch(rf"{prefix}\d+", n)),
                      key=lambda n: int(n[len(prefix):]))

    a_all, b_all, c_all = series("a"), series("b"), series("c")
    route_a_head = [n for n in a_all if int(n[1:]) <= 180]
    route_a_end2 = [n for n in a_all if 190 <= int(n[1:]) <= 310]
    route_a_end1 = [n for n in a_all if int(n[1:]) >= 410]
    if sorted(route_a_head + route_a_end1 + route_a_end2) != sorted(a_all):
        raise SystemExit("route a scene split lost a script")
    used: Counter = Counter()
    out: list[dict] = []
    plan: list[dict] = []
    runs: list[tuple[str, int, int]] = []
    nbody = [0]

    def part(key: str) -> dict:
        title, note = TITLES[key]
        out.append({"kind": "part", "speaker": "", "text": title})
        e = {"part": title, "note": note, "scenes": [], "records": 0, "chars": 0}
        plan.append(e)
        return e

    def scene(e: dict, key: str, label: str, extra: list[str] | None = None) -> None:
        if key not in per:
            raise SystemExit(f"missing script {key}")
        rs = per[key]
        used[key] += 1
        out.append({"kind": "section", "speaker": "", "text": label})
        runs.append((key, nbody[0], len(rs)))
        nbody[0] += len(rs)
        out.extend(rs)
        ch = sum(len(r["text"]) for r in rs)
        e["scenes"].append({"id": key, "section": label, "records": len(rs), "chars": ch})
        e["records"] += len(rs)
        e["chars"] += ch
        for x in extra or []:
            scene(e, x, f"▸ {x}（ライブ演出）")

    def chapter(title_key: str, rows: list[tuple[str, list[str]]]) -> None:
        e = part(title_key)
        n = 0
        for key, extra in rows:
            if key in FORK_BEFORE:
                out.append({"kind": "section", "speaker": "", "text": FORK_BEFORE[key]})
                e["scenes"].append({"id": key, "section": "fork"})
            n += 1
            scene(e, key, f"{n:02d}　{key}", extra)

    chapter("1010", CH1)
    chapter("2010", CH2)
    chapter("3010", CH3)

    # route b (千絵)
    e = part("b")
    for n, k in enumerate(b_all, 1):
        scene(e, k, f"{n:02d}　{k}", ["live_b340"] if k == "b340" else [])

    # route c (紗理奈)
    e = part("c")
    n = 0
    for k in [x for x in c_all if int(x[1:]) < 140]:
        n += 1
        scene(e, k, f"{n:02d}　{k}")
    out.append({"kind": "section", "speaker": "",
                "text": "▸ 幕間 e040（cmain 在此调用：c130 与 c140 之间）"})
    e["scenes"].append({"id": "e040", "section": "fork"})
    scene(e, "e040", f"{n:02d}b　e040（幕間）")
    for k in [x for x in c_all if int(x[1:]) >= 140]:
        n += 1
        scene(e, k, f"{n:02d}　{k}")

    # route a (きらり): head, fork, END1, END2
    e = part("a")
    for n, k in enumerate(route_a_head, 1):
        scene(e, k, f"{n:02d}　{k}", ["live_a080"] if k == "a080" else [])
    out.append({"kind": "section", "speaker": "", "text": ROUTE_FORK})
    e["scenes"].append({"id": "fork", "section": ROUTE_FORK})
    out.append({"kind": "section", "speaker": "", "text": END1_BANNER})
    e["scenes"].append({"id": "end1", "section": END1_BANNER})
    for n, k in enumerate(route_a_end1, 1):
        scene(e, k, f"E1-{n:02d}　{k}")
    out.append({"kind": "section", "speaker": "", "text": END2_BANNER})
    e["scenes"].append({"id": "end2", "section": END2_BANNER})
    for n, k in enumerate(route_a_end2, 1):
        scene(e, k, f"E2-{n:02d}　{k}")

    # shared tail
    e = part("e030")
    out.append({"kind": "section", "speaker": "", "text": FORK_BEFORE["e030"]})
    e["scenes"].append({"id": "e030", "section": "fork"})
    scene(e, "e030", "01　e030（終幕）")

    # appendix
    e = part("app")
    app = ["9020", "gallery_02_04", "gallery_03_03", "gallery_03_04",
           "gallery_04_02", "gallery_08_01", "gallery_08_05", "gallery_10_07",
           "setupforgallery", "setupforreplay", "makerlogo"]
    for n, k in enumerate(app, 1):
        if k in FORK_BEFORE:
            out.append({"kind": "section", "speaker": "", "text": FORK_BEFORE[k]})
            e["scenes"].append({"id": k, "section": "fork"})
        scene(e, k, f"{n:02d}　{k}")
    return out, {"plan": plan, "per": per, "used": used, "body": body, "runs": runs}


def verify(records: list[dict], info: dict) -> dict:
    body = info["body"]
    new = [r for r in records if r["kind"] in TEXT_KINDS]
    old_chars = sum(len(r["text"]) for r in body)
    new_chars = sum(len(r["text"]) for r in new)
    same = (Counter((r["kind"], r["speaker"], r["text"]) for r in new)
            == Counter((r["kind"], r["speaker"], r["text"]) for r in body))
    per = info["per"]
    # per-script internal order: every script's records must sit in the new body
    # as one contiguous run identical to its extracted slice
    seq = [r for r in records if r["kind"] in TEXT_KINDS]
    order_ok = True
    for script, start, n in info["runs"]:
        if seq[start:start + n] != per[script]:
            order_ok = False
            break
    return {
        "old_records": len(body), "new_records": len(new),
        "old_chars": old_chars, "new_chars": new_chars,
        "char_diff": new_chars - old_chars,
        "records_diff": len(new) - len(body),
        "multiset_identical": same,
        "missing_scenes": sorted(set(info["per"]) - set(info["used"]) - DISPATCHERS),
        "dispatchers_unprinted": sorted(set(info["per"]) & DISPATCHERS),
        "duplicated_scenes": sorted(k for k, v in info["used"].items() if v > 1),
        "parts": sum(1 for r in records if r["kind"] == "part"),
        "sections": sum(1 for r in records if r["kind"] == "section"),
        "order_ok": order_ok,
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
    print(f"多重集一致 {rep['multiset_identical']}   part {rep['parts']}  "
          f"section {rep['sections']}")
    print(f"漏印脚本 {rep['missing_scenes']}   重复脚本 {rep['duplicated_scenes']}")
    print(f"派发表（0 段，作结构证据，不入书） {rep['dispatchers_unprinted']}")
    print()
    print(f"{'部':<44}{'幕':>4}{'段':>7}{'字':>10}")
    tot = [0, 0, 0, 0]
    for e in info["plan"]:
        n = len([s for s in e["scenes"] if s.get("records") is not None
                 and s.get("section") != "fork"])
        print(f"{e['part'][:44]:<44}{n:>4}{e['records']:>7}{e['chars']:>10}")
        tot[0] += n
        tot[1] += e["records"]
        tot[2] += e["chars"]
    print(f"{'合计':<44}{tot[0]:>4}{tot[1]:>7}{tot[2]:>10}")

    if "--write" in sys.argv:
        if not rep["multiset_identical"] or rep["char_diff"] or rep["missing_scenes"]:
            raise SystemExit("conservation failed, refusing to write")
        p = write_book(
            root=TREE, records=records, file="data01000.arc", codec="cp932",
            engine="bgi-ethornell", tag="生肉",
            note=("树状重排（正文零改写）：BGI PackFile → DSC → 脚本字符串引用序。"
                  "按 data01000.arc 内 main/amain/bmain/cmain/dmain 的调用表还原"
                  "「共通 3 章 + 千絵(b)／紗理奈(c)／きらり(a) 三线 + ノーマルEND + 附録」。"
                  "きらり线含 END1(a410〜a490) 与 END2 TRUE(a190〜a310) 两结局，正文全保留；"
                  "e020/e021 同文两份亦原样保留。scene 小标题用脚本名（1010/a080…），"
                  "因为原作剧本没有标题字段。"),
        )
        print(f"written {p}")

    if "--struct" in sys.argv:
        per = info["per"]

        def series(prefix: str) -> list[str]:
            return sorted((n for n in per if re.fullmatch(rf"{prefix}\d+", n)),
                          key=lambda n: int(n[len(prefix):]))

        a_all, b_all, c_all = series("a"), series("b"), series("c")
        a_head = [n for n in a_all if int(n[1:]) <= 180]
        a_end2 = [n for n in a_all if 190 <= int(n[1:]) <= 310]
        a_end1 = [n for n in a_all if int(n[1:]) >= 410]
        existing = {
            "book": ROOT,
            "source_record": str(REC.relative_to(DATA.parent)),
            "tree_record": f"data/nitro_records/{TREE}.json",
            "container": str(ARC),
            "scripts": len(per),
            "parts": [e for e in info["plan"]],
            "conservation": rep,
            "structure": {
                "dispatchers": {
                    "main": ["9020"] + [k for k, _ in CH1 + CH2 + CH3]
                            + ["amain", "bmain", "cmain", "e030"],
                    "amain": a_head + ["dmain"] + a_end2,
                    "dmain": a_end1,
                    "bmain": [n for n in b_all if n not in ("b230", "b241", "b242")],
                    "b225": ["b230"], "b230": ["b241", "b242"],
                    "cmain": [n for n in c_all if int(n[1:]) < 140] + ["e040"]
                             + [n for n in c_all if int(n[1:]) >= 140],
                },
                "route_letters": {
                    "a": "きらり（きらり 1,127 处点名 / 恩田 END 除外）",
                    "b": "千絵（949 处）",
                    "c": "樫原＝紗理奈（976 处）",
                },
                "endings": {"きらり_END1": "a410〜a490 (dmain)",
                            "きらり_END2_TRUE": "a190〜a310",
                            "恩田_END": "e020 / e021（同文）",
                            "ノーマル": "e030"},
                "duplicates": {"e020==e021": "4,715 字 ×2（原样保留）",
                               "9020⊂1080": "ライブ场景逐句重复（回想用）"},
                "live_scenes": {"live_1080": "1080 后（0 段）", "live_2230": "2230 后",
                                "live_2231": "2230 后", "live_3230": "3230 后",
                                "live_3270": "3270 后（0 段）", "live_a080": "a080 后",
                                "live_b340": "b340 后"},
            },
            "open_questions": [
                "9000 番台 9020 归附録：它与 1080 的ライブ场景逐句相同，判为回想副本；"
                "若它其实是游戏冷开场，只需前移一节。",
                "きらり END1/END2 的判定依据是正文内容（END2 收在「この、くそったれな"
                "世界に、精一杯の愛をこめて。」＝官方宣传语）＋攻略的解锁顺序，"
                "没有从字节码读出条件本身（amain 的 if 段未反汇编）。",
                "e030 判为ノーマルEND：main 在三个路线派发器之后才引用它，正文是智さん 的"
                "收尾场景；未实机验证。",
                "3121/3131/3132/3122 的嵌套关系来自 main 的引用顺序，非反汇编。",
                "部顺序采用攻略推荐（千絵→紗理奈→きらり END1→END2），"
                "与脚本字母顺序 a/b/c 不同；若要按字母，只需调换部标题，正文不动。",
            ],
        }
        STRUCT.parent.mkdir(parents=True, exist_ok=True)
        payload = json.loads(STRUCT.read_text(encoding="utf-8")) if STRUCT.exists() else {}
        payload["080-Kira Kira"] = existing
        STRUCT.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                          encoding="utf-8")
        print(f"written {STRUCT}")


if __name__ == "__main__":
    main()
