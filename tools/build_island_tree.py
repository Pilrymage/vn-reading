#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""025-Island: rebuild the tree structure (arcs / scenes), body untouched.

The flat record `data/nitro_records/025-Island.json` was produced by
`extract_light_island.py`: 220 scenes from the Chinese patch archive
`ISLAND\\cnscene.int`, in **KIF entry order**, each prefixed with a synthetic
`part` of text `SCENE NNN`.  220 top-level parts is not a structure — it is a
file listing.

This script re-decrypts `cnscene.int` (Frontwing Blowfish; key from the u32 at
8+0x44 of the archive header), rebuilds each scene's records with the same
codec/cleaning as the extractor, keeping the entry name, and asserts the
concatenation equals the flat record's body byte for byte.  The arc boundaries
below are then applied to *that verified* mapping.

Arc evidence
------------
* the game's own walkthrough (seiya-saiga, `ISLAND 攻略`) splits it into
  ■夏編ルート → ■夏蓮ルート → ■紗羅ルート → ■凛音ルート → ■冬編ルート
  → ■真夏編ルート, with the 13 BAD ENDs collected separately;
* the extracted text carries the marks of each arc: `ＥＮＤ『…』` splashes of
  the BAD END set, `NEVERISLAND` right before the winter arc, the date
  `１９９９年８月１６日` and 御原典正 / 夏未 in the 真夏編 block, and a switch of
  speaker names from 漢字 (切那/凛音/紗羅/夏蓮) to Latin (Setsuna/Rinne/Sarah/
  Karen) plus 涅槃 in the winter block.

Body policy: not one character added or removed.  Arcs are printed in play
order (the flat file's order is the archive's authoring order), the relative
order inside every arc is untouched, and the only new records are
`part` / `section` headings.

    python build_island_tree.py --check    # mapping + conservation, writes nothing
    python build_island_tree.py --write
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import extract_light_island as F  # noqa: E402  (skip filter + codecs live there)
from emit import write_book  # noqa: E402
from engine_misc_cs2_kif import Blowfish, MT19937CatSystem, cst_body, cst_strings, kif_entries  # noqa: E402

ROOT = "025-Island"
TREE = "025-Island-tree"
DATA = HERE.parent / "data"
RECORDS = DATA / "nitro_records"

TEXT_KINDS = {"speech", "narration", "choice", "text"}

# scene number ranges (1-based, inclusive) -> part
ARCS = [
    (18, 28, "第一部　序章",
     "序章 11 幕：018 是开场独白（「起初，听到了一丝声响」→「将CD贴在胯部，我踏出了第一步」），"
     "019 是游戏第一个选择（走右／走左，走右即 001 幕的『蝴蝶效应』BAD END），"
     "025–028 被镇长追到海边、遇见凛音、「为什么，会知道我的名字」，「————我，是谁？」，"
     "029 才报出名字「……切那」。说话人仍是「？」「声音」「少女」，尚未具名。"),
    (29, 65, "第二部　夏编　共通路线",
     "夏編共通線：御原家（凛音／玖音）、伽藍堂紗羅、枢都夏蓮三条线共用的一段，"
     "攻略的■夏編ルート。37 幕，SEVE01–06 的选择全落在这一段里。"),
    (66, 107, "第三部　夏莲线",
     "■夏蓮ルート（END『夏蓮』）。42 幕：夏蓮为第一说话人（每幕 86–141 句），"
     "含 074–104 那批 1–7 句的选择微场景（「——因为我喜欢你／迷上你了／爱上你了」），"
     "以及 072 巡警 173 句的镇上骚动段。"),
    (146, 163, "第四部　纱罗线",
     "■紗羅ルート（END『紗羅』）。18 幕：紗羅 47–172 句/幕，" 
     "末段与 万里爱（＝雨兰）在 162 幕交叉，收在 163 幕「因为相信着——所以我们才在这里」。"),
    (108, 142, "第五部　凛音线",
     "■凛音ルート（攻略要求先通关夏蓮／紗羅）。35 幕：凛音 122–294 句/幕，"
     "140 幕为收束；141–142 是巡警视角的尾声（「我被发现已经是两天后的事情了」→「纯白所覆盖」）。"
     "该线通关后标题画面变为 NEVER ISLAND。"),
    (164, 198, "第六部　真夏编（1999 年・真相）",
     "■真夏編ルート。35 幕：165 幕给出「１９９９年８月１６日」，"
     "187–189 幕推证凛音并非御原家之女（御原典正／煤纹病／X 染色体），"
     "191–192 幕切那向玖音低头、玖音问「……回答，决定好了吗？」。"
     "197–198 幕为转入冬编的桥（万里爱＝雨兰、梦、Rinne「跟我一起来」）。"),
    (143, 145, "第七部　幕间（纯白世界序幕・短篇与台词集）",
     "三幕插页，不属于任何一条线的正篇：143 是「纯白的世界」冷开场（与 061 幕同一意象），"
     "144 是夏蓮在镇上被巡警追的喜剧短篇（「呀呼，我自由了！」），"
     "145 是 20 句的人物台词集（Rinne／Karen／Sarah／Setsuna 各 4–5 句）。"),
    (199, 220, "第八部　冬编「NEVER ISLAND」",
     "■冬編ルート（一本道、无分支）。22 幕：地下都市「西１区」「第四层——原居民区」、"
     "雪与暴动；说话人整体切换为 Setsuna／Rinne／Sarah／Karen／涅槃（拉丁名），"
     "220 幕收在「去往，那个夏天——————」。"),
    (1, 17, "附录　BAD END 回收短篇",
     "17 幕，其中 13 幕末尾自带「ＥＮＤ『…』」题名，与攻略的 13 个 BAD END 逐一对应："
     "蝴蝶效应／轮回的终结／第二位时间旅行者／新的世界，真正的自己／未来预想图／让梦一直延续／"
     "继承人／第三位时间旅行者／妥协的终点／被蛇缠住的男人／她是哪里的孩子／Think about her／"
     "谢谢你，再见。001 幕同时是游戏第一个选择（序章 019 幕「走右」）的分支终点。"
     "其余 4 幕（007/008/012/014）是同一批回收里的过渡片段。"),
]


def load_flat() -> list[dict]:
    d = json.loads((RECORDS / f"{ROOT}.json").read_text(encoding="utf-8"))
    return d["records"]


def rebuild_from_archive() -> list[tuple[str, list[dict]]]:
    """Reproduce `extract_light_island.build()` scene by scene, keeping the name."""
    raw = F.ARCHIVE.read_bytes()
    entries = kif_entries(raw)
    seed = int.from_bytes(raw[8 + 0x44:8 + 0x48], "little")
    bf = Blowfish((MT19937CatSystem(seed).rand()).to_bytes(4, "little"))
    out: list[tuple[str, list[dict]]] = []
    for name, off, size in entries:
        if off + size > len(raw) or size < 64:
            continue
        data = bf.dec_bytes(raw[off:off + size])
        body = cst_body(data)
        if not body:
            continue
        pairs, _kana, _han = F.scene_texts(body)
        if not pairs:
            continue
        recs: list[dict] = []
        for spk_raw, text_raw in pairs:
            try:
                if F.KANA.search(text_raw.decode("cp932")):
                    continue
            except UnicodeDecodeError:
                pass
            spk = F.CTRL.sub("", spk_raw.decode("gbk", "ignore")).strip("\u3000 ")
            text = F.CTRL.sub("", text_raw.decode("gbk", "ignore"))
            text = text.replace("\\n", "\n").replace("\\r", "")
            text = F.RUBY.sub(r"\1", text)
            text = re.sub(r"\\[A-Za-z@][0-9A-Za-z]*;?", "", text)
            for line in text.split("\n"):
                line = line.strip("\u3000 ").strip()  # write_book() also strips tab/CR
                if not line or any(c in F.MOJIBAKE for c in line):
                    continue
                recs.append({
                    "kind": "speech" if spk else "narration",
                    "speaker": spk,
                    "text": line,
                })
        if not recs:
            continue
        out.append((name, recs))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()
    if not (args.check or args.write):
        args.check = True

    flat = load_flat()
    body = [r for r in flat if r["kind"] in TEXT_KINDS]
    flat_chars = sum(len(r["text"]) for r in body)
    flat_part_texts = [r["text"] for r in flat if r["kind"] == "part"]
    print(f"flat: {len(flat)} 条，正文 {len(body)} 段 / {flat_chars} 字；"
          f"part {len(flat_part_texts)} 个（{flat_part_texts[0]} … {flat_part_texts[-1]}）")

    per_entry = rebuild_from_archive()
    rebuilt = [r for _n, recs in per_entry for r in recs]
    ok = rebuilt == body
    print(f"archive rebuild == flat body: {ok}（{len(per_entry)} 个场景有正文）")
    if not ok:
        for i, (a, b) in enumerate(zip(rebuilt, body)):
            if a != b:
                print(f"!! 第 {i} 条起不一致:\n   archive={a}\n   record ={b}")
                break
        raise SystemExit("重建与平铺本不一致，未继续")

    # ---- scene table, numbered exactly like the flat record's SCENE NNN
    scenes = []
    for i, (name, recs) in enumerate(per_entry, start=1):
        spk = collections.Counter(r["speaker"] for r in recs if r["speaker"])
        latin = sum(v for k, v in spk.items() if re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", k))
        scenes.append({
            "scene": i, "entry": name, "recs": len(recs),
            "chars": sum(len(r["text"]) for r in recs),
            "speakers": spk.most_common(4),
            "latin_share": round(latin / max(sum(spk.values()), 1), 2),
            "first": next((r["text"] for r in recs if r["text"]), "")[:40],
            "last": next((r["text"] for r in reversed(recs) if r["text"]), "")[:40],
        })
    by_no = {s["scene"]: s for s in scenes}

    covered = []
    for lo, hi, _title, _why in ARCS:
        covered.extend(range(lo, hi + 1))
    if sorted(covered) != list(range(1, len(scenes) + 1)):
        missing = set(range(1, len(scenes) + 1)) - set(covered)
        dupes = [n for n, c in collections.Counter(covered).items() if c > 1]
        raise SystemExit(f"幕区间未覆盖全部场景：漏 {sorted(missing)[:10]} 重 {sorted(dupes)[:10]}")

    # ---- build in play order
    new: list[dict] = []
    arc_report = []
    for lo, hi, title, why in ARCS:
        sel = [by_no[n] for n in range(lo, hi + 1)]
        recs = [r for n in range(lo, hi + 1) for r in per_entry[n - 1][1]]
        chars = sum(len(r["text"]) for r in recs)
        spk = collections.Counter(r["speaker"] for r in recs if r["speaker"])
        span = f"SCENE {lo:03d}–{hi:03d}"
        new.append({"kind": "part", "speaker": "", "text": title})
        new.append({"kind": "section", "speaker": "", "text":
                    f"{title.split('　', 1)[-1]}　{span}　{hi - lo + 1} 幕 / {len(recs)} 段 / {chars} 字"})
        new.append({"kind": "section", "speaker": "", "text": why})
        for n in range(lo, hi + 1):
            s = by_no[n]
            top = "／".join(f"{k} {v}" for k, v in s["speakers"][:3]) or "—"
            new.append({"kind": "section", "speaker": "", "text":
                        f"▸ {s['entry']}（SCENE {n:03d}）　{s['recs']} 段 / {s['chars']} 字　主名：{top}"})
            new.extend(per_entry[n - 1][1])
        arc_report.append({
            "title": title, "span": span, "scenes": hi - lo + 1,
            "recs": len(recs), "chars": chars, "speakers": spk.most_common(6),
            "scene_numbers": [lo, hi],
        })

    # ---- conservation
    new_body = [r for r in new if r["kind"] in TEXT_KINDS]
    new_chars = sum(len(r["text"]) for r in new_body)
    multiset_ok = (collections.Counter(r["text"] for r in body)
                   == collections.Counter(r["text"] for r in new_body))
    # per-arc internal order must be the flat order
    order_ok = True
    ptr = 0
    for rep in arc_report:
        lo, hi = rep["scene_numbers"]
        want = [r for n in range(lo, hi + 1) for r in per_entry[n - 1][1]]
        got = new_body[ptr:ptr + len(want)]
        if got != want:
            order_ok = False
            print(f"!! {rep['title']}: 幕内顺序被打乱")
        ptr += len(want)

    dup = sum(v - 1 for v in collections.Counter(r["text"] for r in new_body).values() if v > 1)
    print(f"\n新记录: 正文 {len(new_body)} 段 / {new_chars} 字（原 {len(body)} 段 / {flat_chars} 字，差 {new_chars - flat_chars}）")
    print(f"  多重集一致 {multiset_ok}　字数相等 {new_chars == flat_chars}　幕内顺序不变 {order_ok}")
    print(f"  重复正文字行 {dup} 条　部 {len(ARCS)}　section {sum(1 for r in new if r['kind']=='section')}")
    for rep in arc_report:
        print(f"  {rep['title']:<28s} {rep['span']}  {rep['scenes']:3d} 幕  "
              f"{rep['recs']:5d} 段  {rep['chars']:7d} 字")
    if not (multiset_ok and new_chars == flat_chars and order_ok):
        raise SystemExit("守恒检查未通过，未写文件")

    if args.write:
        note = (
            "由 025-Island.json 重排：正文零增删（多重集与字数相等，弧内顺序不变），只插入 part/section。"
            "原记录把 220 个场景各写成一个 part（SCENE 001–220，等于文件清单）；"
            "本部次按攻略的路线顺序重排（序章→夏編共通→夏蓮→紗羅→凛音→真夏編→幕間→冬編→附錄 BAD END），"
            "部=弧，section=场景（文件名 + 段数/字数/主名）。弧界依据见 data/剧情结构_Island.md。"
        )
        write_book(root=TREE, records=new,
                   file="ISLAND\\cnscene.int (KIF -> CatScene zlib, Frontwing Blowfish)",
                   codec="gbk", engine="catsystem2-kif", tag="熟肉", note=note,
                   title="ISLAND（树状重排）")
        back = json.loads((RECORDS / f"{TREE}.json").read_text(encoding="utf-8"))
        wb = [r for r in back["records"] if r["kind"] in TEXT_KINDS]
        after_ok = (collections.Counter(r["text"] for r in wb)
                    == collections.Counter(r["text"] for r in body)
                    and sum(len(r["text"]) for r in wb) == flat_chars)
        print(f"写盘后复核：正文 {len(wb)} 段 / {sum(len(r['text']) for r in wb)} 字  守恒={after_ok}")
        if not after_ok:
            raise SystemExit("写盘后守恒复核失败")
        out = DATA / "engine_trials" / "struct_island.json"
        out.write_text(json.dumps({
            "work": "025-Island",
            "engine": "CatSystem2 + Frontwing Blowfish (KIF)",
            "source": "ISLAND\\cnscene.int（汉化补丁），499 条目 / 220 个有中文正文",
            "record": f"data/nitro_records/{ROOT}.json",
            "tree": f"data/nitro_records/{TREE}.json",
            "walkthrough": "https://seiya-saiga.com/game/frontwing/island.html",
            "arcs": arc_report,
            "scenes": scenes,
            "conservation": {
                "body_records": len(body), "body_chars": flat_chars,
                "tree_body_records": len(new_body),
                "tree_body_chars": new_chars, "char_diff": new_chars - flat_chars,
                "multiset_equal": multiset_ok, "arc_order_preserved": order_ok,
                "duplicate_body_lines": dup,
            },
        }, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"-> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
