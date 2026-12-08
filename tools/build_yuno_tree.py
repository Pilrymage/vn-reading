#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""014-YU-NO: rebuild the flat record as a route tree.

Why the flat record is unreadable: `extract_yuno.py` walked `vMES.ARC` in
*archive order*, which is ASCII-sorted by file name, so the book reads
`01.MES 01I.MES 01I_2.MES 01_01.MES … 02.MES … Z77_02.MES` — every location's
four to nine scene files interleaved with item-response scripts, and the five
heroine routes interleaved with the prologue.

What the bytecode says (all of it re-derivable, see build_yuno_probe*.py):

  * 904 `.MES` scripts, 885 with prose.  The file name is
    `<world><room>[_<event><variant>].MES`; `I` = item-look-up script,
    `P<room>_<n>` = command-menu script.
  * No `JUMP` table needed: a script names its successor as a lowercase ASCII
    string (`01_02.mes`) inside the bytecode, which yields 1,797 real edges.
  * World letters are not guesses — room numbers mean the same place in every
    world (01 自室, 02 リビング, 05 学校前 …), which is exactly YU-NO's
    parallel-world premise: same town, different history.
  * Route ownership follows the scripts' own speaker mix and the endings the
    game ships: C_END / C3_END 亜由美, D3_END 澪, E3_END 神奈, END ユーノ.

Output: `data/nitro_records/014-YU-NO-tree.json`, parts + sections only, body
text byte-identical to the flat record (verified: same multiset, same chars).
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_ai5 import Ai5Arc  # noqa: E402
from extract_yuno import build_records  # noqa: E402
from emit import write_book, TEXT_KINDS  # noqa: E402

BASE = Path(r"F:\Galgame\_extract\014-YU-NO\YU-NO")
DATA = Path(__file__).resolve().parent.parent / "data"
FLAT = DATA / "nitro_records" / "014-YU-NO.json"
TREE = DATA / "nitro_records" / "014-YU-NO-tree.json"
STRUCT = DATA / "engine_trials" / "struct_yuno.json"

# ---------------------------------------------------------------------------
# location names.  Only what the game itself prints in the room script is used;
# rooms whose first line names nothing keep a bare number.
ROOMS = {
    1: "自室", 2: "リビング", 3: "亜由美の部屋", 4: "自宅前", 5: "学校前",
    6: "1階ホール", 7: "2階廊下", 8: "研究室", 9: "保健室", 10: "屋上",
    16: "龍蔵寺の屋敷前", 18: "海岸", 19: "シティホテル前", 20: "1101号室",
    21: "セントラル街", 22: "三角山", 24: "ジオ・テクニクス前",
    25: "喫茶店EVENING", 27: "高台", 28: "公園", 29: "中庭", 30: "枯れ井戸",
    31: "土蔵前", 33: "書斎のドアの前", 35: "書斎", 36: "有馬のオフィス",
}
ZROOMS = {
    50: "森", 51: "ボーダー", 53: "家の前", 56: "砂漠", 58: "砂漠",
    68: "帝都", 73: "庭園",
}
CAVE = {
    0: "封鎖された出口", 1: "奧へ進む", 2: "静かな通路", 3: "同じに見える道",
    4: "一本道", 5: "続く道", 6: "二股", 7: "じめじめした場所", 8: "プレート",
    9: "じめじめした場所", 10: "二股", 11: "じめじめした場所", 12: "一人",
    14: "行き止まり", 15: "石の小部屋", 16: "暗闇", 17: "棺の下の階段",
}

PART_TITLES = {
    "P1": "第一部　序章・第一世界（現代編：美月・絵里子）",
    "P2": "第二部　亜由美線（C 世界）",
    "P3": "第三部　澪線（D 世界・洞窟）",
    "P4": "第四部　神奈線（E 世界）",
    "P5": "第五部　香織線（F 世界）",
    "P6": "第六部　世界跳躍・異世界編（A／Z 世界・ユーノ）",
    "P7": "第七部　附録（おまけ・コマンド表・システム）",
}

SPECIAL_PREFIX = ("OPEN", "END", "SP", "DEMO", "OMA", "CROG", "CROS", "HINT",
                  "ONGAKU", "MENU", "MAP", "DEF", "LOGO", "START", "SAVER",
                  "KANJI", "FLAGINI", "INIT", "NAME", "MUSICMODE", "WARP")


def family(name: str) -> str:
    stem = name.rsplit(".", 1)[0]
    if re.match(r"^DA\d", stem):
        return "D_A"
    if stem.startswith("D_A"):
        return "D_A"
    if stem.startswith("D_B"):
        return "D_B"
    if stem.startswith("D_C"):
        return "D_C"
    if re.match(r"^\d", stem):
        return "NUM"
    m = re.match(r"^([A-Z]+)", stem)
    return m.group(1) if m else "?"


def room_of(name: str) -> int | None:
    stem = name.rsplit(".", 1)[0]
    # DA1706_B is D_A17-06-B with the second underscore dropped by the author
    m = re.match(r"^DA(\d{2})\d", stem)
    if m:
        return int(m.group(1))
    m = re.search(r"(\d+)", stem)
    return int(m.group(1)) if m else None


def skey(name: str) -> tuple:
    """Order inside one location: base scene, its events, item script, command."""
    stem = name.rsplit(".", 1)[0]
    m = re.match(r"^[A-Z_]*?(\d+)", stem)
    rest = stem[m.end():] if m else stem
    item = 1 if rest.startswith("I") else 0
    rest = rest[1:] if item else rest
    mm = re.match(r"^_(\d+)([A-Z]*)", rest)
    ev, let = (int(mm.group(1)), mm.group(2)) if mm else (0, "")
    return (item, ev, let, rest, stem)


def placement(name: str) -> tuple[str, str, str, tuple]:
    """-> (part id, section key, section title, sort key)."""
    stem = name.rsplit(".", 1)[0]
    fam = family(name)
    r = room_of(name)

    # ---- endings / bad ends ------------------------------------------------
    if stem.endswith("END") or stem.endswith("END2"):
        if fam == "C":
            return ("P2", "900-END", "▸ 結末　亜由美線の三つの幕切れ（C_END／C2_END／C3_END）",
                    (0, 0, stem))
        if fam == "D":
            return ("P3", "900-END", "▸ 結末　澪との日々（D3_END）", (0, 0, stem))
        if fam == "E":
            return ("P4", "900-END", "▸ 結末　神奈との日々（E3_END）", (0, 0, stem))
        if fam == "B":
            return ("P1", "900-BAD", "▸ バッドエンド　龍蔵寺の屋敷（B2END／B2END2）",
                    (0, 0, stem))
        if fam == "END":
            return ("P6", "900-TRUE", "▸ 真エンディング（END）", (0, 0, stem))

    # ---- 第一世界 ----------------------------------------------------------
    if stem == "OPEN":
        return ("P1", "000-OPEN", "▸ 開幕（OPEN）　母と父と赤ん坊", (0, 0))
    if fam == "NUM":
        room = ROOMS.get(r)
        if r is None or r > 36:
            return ("P1", "950-OTHER", "▸ その他の脚本", (0, 0, stem))
        label = f"▸ {r:02d} {room}" if room else f"▸ {r:02d}"
        return ("P1", f"1{r:02d}", label, skey(name))
    if fam == "P":
        room = ROOMS.get(r)
        label = f"▸ {r:02d} {room}" if room else f"▸ {r:02d}"
        return ("P1", f"1{r:02d}", label, (2,) + skey(name))
    if fam == "B":
        return ("P1", "800-BI", "▸ 人物別・物品応答（B01I–B16I）", skey(name))

    # ---- 各ルート ----------------------------------------------------------
    if fam == "C":
        room = ROOMS.get(r)
        label = f"▸ C{r:02d} {room}" if room else f"▸ C{r:02d}"
        return ("P2", f"1{r:02d}", label, skey(name))
    if fam == "D":
        room = ROOMS.get(r)
        label = f"▸ D{r:02d} {room}" if room else f"▸ D{r:02d}"
        return ("P3", f"1{r:02d}", label, skey(name))
    if fam in ("D_A", "D_B", "D_C"):
        slot = {"D_A": "2", "D_B": "3", "D_C": "4"}[fam]
        room = CAVE.get(r)
        if r is None:
            return ("P3", f"{int(slot) - 1}99", f"▸ 洞窟 {fam}（分岐入口）", skey(name))
        label = (f"▸ 洞窟 {r:02d} {room}　（{fam}）" if room
                 else f"▸ 洞窟 {r:02d}　（{fam}）")
        return ("P3", f"{slot}{r:02d}", label, skey(name))
    if fam == "E":
        room = ROOMS.get(r)
        label = f"▸ E{r:02d} {room}" if room else f"▸ E{r:02d}"
        return ("P4", f"1{r:02d}", label, skey(name))
    if fam == "F":
        room = ROOMS.get(r)
        label = f"▸ F{r:02d} {room}" if room else f"▸ F{r:02d}"
        return ("P5", f"1{r:02d}", label, skey(name))
    if fam == "Z":
        room = ZROOMS.get(r)
        var = re.match(r"^Z\d+([A-Z])", stem)
        tag = f"Z{r:02d}" + (var.group(1) if var else "")
        label = f"▸ {tag} {room}" if room else f"▸ {tag}"
        key = f"1{r:02d}" + (var.group(1) if var else "")
        return ("P6", key, label, skey(name))
    if fam == "A":
        if stem.startswith("A_"):
            m2 = re.match(r"^A_(\d+)", stem)
            ch = int(m2.group(1)) if m2 else 0
            return ("P6", f"02{ch:02d}", f"▸ 宝玉の洞窟 A_{ch:02d}", skey(name))
        room = ROOMS.get(r)
        label = f"▸ 並行世界 {r:02d} {room}" if room else f"▸ 並行世界 {r:02d}"
        return ("P6", f"03{r:02d}-A", label, skey(name))
    if fam == "WARP":
        return ("P6", "010-WARP", "▸ 世界跳躍（A.D.M.S.）",
                (0, 0, "", len(stem), stem))

    # ---- 附録 --------------------------------------------------------------
    if fam == "SP":
        if "CG" in stem:
            return ("P7", "70-CG", "▸ おまけ　CG モード解説（SP_CG）", skey(name))
        return ("P7", "10-SP", "▸ おまけ　スペシャル（SP00–SP56）", skey(name))
    if fam == "DEMO":
        return ("P7", "40-DEMO", "▸ コマンド表（DEMO：使う・移動・調べる）", skey(name))
    if fam == "OMA":
        return ("P7", "20-OMA", "▸ おまけ　OMA", skey(name))
    if stem in ("CROG",):
        return ("P7", "30-CROG", "▸ 番外　絵里子先生の追試（CROG）", skey(name))
    if fam == "HINT":
        return ("P7", "50-HINT", "▸ ヒント機能（神奈）", skey(name))
    if fam == "ONGAKU":
        return ("P7", "60-ONGAKU", "▸ 音楽モード（ONGAKU）", skey(name))
    return ("P7", "90-SYS", "▸ システムテキスト", skey(name))


def build_tree(by_script: dict[str, list[dict]]) -> tuple[list[dict], dict]:
    groups: dict[str, dict[str, tuple[str, list[dict]]]] = defaultdict(dict)
    placed: dict[str, str] = {}
    for name, recs in by_script.items():
        part, sk, title, order = placement(name)
        cur = groups[part].get(sk)
        if cur is None:
            groups[part][sk] = (title, [(order, name)])
        else:
            assert cur[0] == title, (sk, name, cur[0], title)
            cur[1].append((order, name))
        placed[name] = part

    out: list[dict] = []
    plan: dict[str, list] = {}
    for pid in sorted(groups, key=lambda p: int(p[1:])):
        out.append({"kind": "part", "speaker": "", "text": PART_TITLES[pid]})
        rows = []
        for sk in sorted(groups[pid]):
            title, members = groups[pid][sk]
            out.append({"kind": "section", "speaker": "", "text": title})
            for order, name in sorted(members):
                out.extend(by_script[name])
            rows.append({"section": title, "scripts": [n for _, n in sorted(members)]})
        plan[pid] = rows
    return out, plan


def multiset(recs: list[dict]) -> Counter:
    return Counter((r["kind"], r.get("speaker") or "", r["text"])
                   for r in recs if r.get("kind") in TEXT_KINDS)


def main(argv: list[str]) -> int:
    write = "--write" in argv
    arc = Ai5Arc(BASE / "vMES.ARC")
    flat = json.loads(FLAT.read_text(encoding="utf-8"))
    flat_recs = [{"kind": r["kind"], "speaker": r.get("speaker") or "",
                  "text": r["text"]} for r in flat["records"]]

    records, stats = build_records(arc)
    # split the freshly extracted stream back into per-script blocks
    by_script: dict[str, list[dict]] = {}
    cur = None
    for r in records:
        if r["kind"] == "part":
            m = re.match(r"^.*?（(.+)）$", r["text"])
            cur = m.group(1) if m else r["text"]
            by_script[cur] = []
            continue
        if cur is None:
            raise SystemExit("record before first part marker")
        by_script[cur].append(r)

    new_recs, plan = build_tree(by_script)

    old_ms, new_ms = multiset(flat_recs), multiset(new_recs)
    old_chars = sum(len(r["text"]) for r in flat_recs if r["kind"] in TEXT_KINDS)
    new_chars = sum(len(r["text"]) for r in new_recs if r["kind"] in TEXT_KINDS)
    print(f"原书  {len(flat_recs):>6} 段 / {old_chars:>9} 字")
    print(f"新书  {sum(1 for r in new_recs if r['kind'] in TEXT_KINDS):>6} 段 / "
          f"{new_chars:>9} 字   差 {new_chars - old_chars:+d} 字")
    print(f"多重集一致: {old_ms == new_ms}   缺: {sum((old_ms - new_ms).values())}   "
          f"多: {sum((new_ms - old_ms).values())}")
    parts = sum(1 for r in new_recs if r["kind"] == "part")
    secs = sum(1 for r in new_recs if r["kind"] == "section")
    print(f"part {parts} 条，section {secs} 条")
    for pid, rows in plan.items():
        body = [n for row in rows for n in row["scripts"]]
        chars = sum(len(r["text"]) for n in body for r in by_script[n]
                    if r["kind"] in TEXT_KINDS)
        n_rec = sum(1 for n in body for r in by_script[n] if r["kind"] in TEXT_KINDS)
        print(f"  {pid} {PART_TITLES[pid]:<44} {len(rows):>3} 节 / "
              f"{len(body):>3} 幕 / {n_rec:>6} 段 / {chars:>8} 字")
    if old_ms != new_ms:
        print("!! 正文有差异，拒绝写出")
        return 1
    if new_chars != old_chars:
        print("!! 字数不守恒，拒绝写出")
        return 1

    # ---- evidence pack -----------------------------------------------------
    by_text: dict[str, list[str]] = defaultdict(list)
    for name, recs in by_script.items():
        body = "\n".join(r["text"] for r in recs if r["kind"] in TEXT_KINDS)
        by_text[body].append(name)
    twins = [sorted(ns) for ns in by_text.values() if len(ns) > 1]
    twin_fam = Counter("=".join(sorted({family(n) for n in ns})) for ns in twins)
    fam_chars: Counter = Counter()
    fam_scripts: Counter = Counter()
    for name, recs in by_script.items():
        fam_scripts[family(name)] += 1
        fam_chars[family(name)] += sum(len(r["text"]) for r in recs
                                       if r["kind"] in TEXT_KINDS)
    STRUCT.parent.mkdir(parents=True, exist_ok=True)
    STRUCT.write_text(json.dumps({
        "arc": str(BASE / "vMES.ARC"),
        "scripts_with_prose": len(by_script),
        "verify": {
            "flat_records": len(flat_recs), "flat_chars": old_chars,
            "tree_body_records": sum(1 for r in new_recs
                                     if r["kind"] in TEXT_KINDS),
            "tree_body_chars": new_chars, "char_diff": new_chars - old_chars,
            "multiset_equal": old_ms == new_ms,
            "parts": parts, "sections": secs,
        },
        "parts": {pid: {"title": PART_TITLES[pid],
                        "chars": sum(len(r["text"]) for n_ in
                                     [x for row in rows for x in row["scripts"]]
                                     for r in by_script[n_]
                                     if r["kind"] in TEXT_KINDS),
                        "sections": [{"title": row["section"],
                                      "scripts": row["scripts"]} for row in rows]}
                  for pid, rows in plan.items()},
        "families": {f: {"scripts": fam_scripts[f], "chars": fam_chars[f]}
                     for f in sorted(fam_chars, key=lambda k: -fam_chars[k])},
        "text_identical_twins": {"total_groups": len(twins),
                                 "by_family_pair": dict(twin_fam),
                                 "groups": twins},
        "room_names": {str(k): v for k, v in ROOMS.items()},
        "z_room_names": {str(k): v for k, v in ZROOMS.items()},
    }, ensure_ascii=False, indent=1), encoding="utf-8")

    if not write:
        print("\n(dry run: 未写文件；加 --write 落盘)")
        return 0
    write_book(root="014-YU-NO-tree", records=new_recs, file="YU-NO/vMES.ARC",
               codec="cp932", engine="ai5win",
               note=("AI5WIN vMES.ARC 全 904 脚本按「世界＋地点」重排：序章／亜由美(C)／"
                     "澪(D)／神奈(E)／香織(F)／跳躍・異世界(A・Z)／附録。正文与原记录逐条相同。"),
               title="この世の果てで恋を唄う少女YU-NO")
    print(f"-> {TREE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
