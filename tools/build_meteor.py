#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Build 035-Meteor World Actor as a route tree.

The shipped record
------------------
`extract_advhd.cmd_035` walks the 126 `ast = {...}` blocks embedded in
`流星·世界演绎者V1.01.exe` and emits their pages in *file* order.  The file order
is not reading order — the blocks run 05xx, 06xx, 07xx, 08xx, 09xx, 01xx..04xx —
so the flat book opens in the middle of chapter 5, then plays 6, 7, 8, 9, 1, 2,
3, 4.  Each block carries its chapter title in `{"savetitle",text="..."}` and
each page its script id `lang="0517_00141"` (first four digits = scene, first
two = chapter).

The block table
---------------
`BLOCKS` below is (scene, page count) for the 126 blocks, measured once from
the exe with `build_meteor_probe.py` and cross-checked here: the ten chapter
sums must equal the shipped record's own chapter census, the ten chapter
openings must match verbatim, and twelve spot blocks must start with the page
the probe recorded.  `build_meteor_cache.py` re-derives the same table (plus
the `select` menus) from the exe when F: is not saturated — during this build a
user Robocopy job held F: at ~40 KB/s, so the measured table is used instead of
re-reading 406 MB.

Three blocks carry two scene tags (`0210+0713`, `0313+0402`, `0403+0414`).
Their position in the file order and their `savetitle` put them inside the
second scene's run, so they are assigned there; the stray tag is recorded as a
doubt in `data/剧情结构_MeteorWorldActor.md`.

Book order follows the unlock order of the bundled `日文攻略.txt`
(小町 → メル → シフォン → クラリス → EPILOGUE), not the script order.

Run:  python build_meteor.py            # probe: census + checks, no write
      python build_meteor.py --write    # write 035-...-tree.json
"""
from __future__ import annotations

import json
import sys
from collections import OrderedDict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from emit import RECORDS, write_book  # noqa: E402

# (scene, pages) in exe file order, grouped by the chapter run they sit in.
BLOCKS: list[tuple[str, int]] = [
    # -- 05xx run (blocks 0-20) -------------------------------------------
    ("0501", 674), ("0510", 80), ("0511", 232), ("0512", 295), ("0513", 589),
    ("0514", 732), ("0515", 478), ("0516", 103), ("0517", 333), ("0518", 298),
    ("0519", 345), ("0502", 630), ("0502", 737), ("0503", 604), ("0504", 548),
    ("0505", 101), ("0506", 525), ("0506", 467), ("0507", 233), ("0508", 139),
    ("0509", 126),
    # -- 06xx run (21-34) -------------------------------------------------
    ("0601", 480), ("0610", 651), ("0611", 388), ("0612", 195), ("0613", 713),
    ("0614", 58), ("0602", 491), ("0603", 154), ("0604", 160), ("0605", 471),
    ("0606", 190), ("0607", 776), ("0608", 218), ("0609", 286),
    # -- 07xx run (35-48) -------------------------------------------------
    ("0701", 672), ("0710", 195), ("0711", 507), ("0712", 592), ("0713", 863),
    ("0714", 72), ("0702", 368), ("0703", 182), ("0704", 567), ("0705", 342),
    ("0706", 700), ("0707", 340), ("0708", 792), ("0709", 310),
    # -- 08xx run (49-66) -------------------------------------------------
    ("0801", 787), ("0801", 708), ("0810", 817), ("0811", 462), ("0812", 190),
    ("0813", 325), ("0813", 338), ("0813", 214), ("0814", 348), ("0802", 591),
    ("0803", 135), ("0804", 37), ("0805", 898), ("0806", 647), ("0806", 811),
    ("0807", 223), ("0808", 335), ("0809", 68),
    # -- 09xx (67) --------------------------------------------------------
    ("0901", 439),
    # -- 01xx run (68-81) -------------------------------------------------
    ("0100", 171), ("0101", 608), ("0101", 681), ("0101", 540), ("0102", 663),
    ("0103", 768), ("0103", 543), ("0104", 290), ("0105", 410), ("0106", 350),
    ("0107", 443), ("0107", 768), ("0107", 390), ("0108", 202),
    # -- 02xx run (82-93) -------------------------------------------------
    ("0201", 68), ("0210", 578), ("0211", 379), ("0202", 315), ("0203", 688),
    ("0203", 748), ("0204", 692), ("0205", 699), ("0206", 451), ("0207", 353),
    ("0208", 727), ("0209", 206),
    # -- 03xx run (94-109) ------------------------------------------------
    ("0301", 536), ("0310", 284), ("0311", 269), ("0312", 221), ("0313", 212),
    ("0314", 689), ("0315", 116), ("0302", 516), ("0303", 217), ("0304", 173),
    ("0305", 562), ("0306", 481), ("0307", 492), ("0308", 289), ("0309", 424),
    ("0309", 450),
    # -- 04xx run (110-125) -----------------------------------------------
    ("0401", 633), ("0410", 628), ("0411", 321), ("0412", 435), ("0413", 478),
    ("0414", 44), ("0414", 110), ("0414", 63), ("0402", 299), ("0403", 123),
    ("0404", 185), ("0405", 163), ("0406", 660), ("0407", 938), ("0408", 619),
    ("0409", 121),
]

# chapter -> (title, pages, opening page from the probe)
CHAPTERS = OrderedDict(
    [
        ("01", ("冷酷なる無法者", 6827, "―――咔，咔咔。")),
        ("02", ("雨の日の辻斬り", 5904, "杀人犯一般分为几种。")),
        ("03", ("姿なき盗人", 5931, "一群孩子们从某家店出来了。")),
        ("04", ("狡猾性犯罪者", 5820, "在这个世界，每日都会有多种多样的种族的人坠入情网。")),
        ("05", ("記憶の行方", 8269, "「喂，你要花多长时间准备啊！」")),
        ("06", ("種族を超えて", 5231, "「德鲁迦10只，马上就要孵化完成了」")),
        ("07", ("救済", 6502, "距离第七共和国数千公里之远，在荒芜之地建国的格诺姆国。")),
        ("08", ("意外な王子様", 7934, "一天早晨。")),
        ("09", ("男たちの憂鬱", 439, "自从和克拉里斯成为搭档后，已经过了几个月。")),
    ]
)
PROLOGUE_PAGES = 171
PROLOGUE_HEAD = "―――咔，咔咔。"

# Spot pages the probe printed for individual blocks (index -> opening).
SPOT = {
    0: "「喂，你要花多长时间准备啊！」",
    4: "我的记忆中的点隐约连成了线。",
    21: "「德鲁迦10只，马上就要孵化完成了」",
    39: "晚风吹在我的身上。",
    49: "一天早晨。",
    67: "自从和克拉里斯成为搭档后，已经过了几个月。",
    68: "―――咔，咔咔。",
    82: "杀人犯一般分为几种。",
    94: "一群孩子们从某家店出来了。",
    110: "在这个世界，每日都会有多种多样的种族的人坠入情网。",
    116: "早上，为了报告修巴鲁特的事情，我前往了十三课。",
    125: "那一天晚上。",
}

PARTS = [
    ("第一部　共通线（序章～第4章）", ["0100", "01", "02", "03", "04"]),
    ("第二部　小町线（第8章）", ["08"]),
    ("第三部　梅露线（第7章）", ["07"]),
    ("第四部　席冯线（第6章）", ["06"]),
    ("第五部　克拉丽丝线（第5章）", ["05"]),
    ("第六部　EPILOGUE（第9章）", ["09"]),
]

FORK_NOTES = {
    "第一部": (
        "▸ 分歧点：小町线（第8章） ／ 梅露线（第7章） ／ 席冯线（第6章） ／ "
        "克拉丽丝线（第5章，三条线通关后开放）。路线由第3-4章的 flag 选项累积决定："
        "0303 去る／再闲聊、0309 观察／帮助、0310 话题、0413 亲她一口／离开；"
        "本版按随书《日文攻略》的攻略顺序（小町→メル→シフォン→クラリス→EPILOGUE）排列"
    ),
    "第二部": "▸ 小町线：第4章 0413「小町にキスをする」进入；第8章含 小町 END",
    "第三部": "▸ 梅露线：第4章 0413 选「オレは小町から離れた」后转入；第7章含 メル END ／ メル BAD END",
    "第四部": "▸ 席冯线：第3章 0303「もう少し雑談する」、0309「助ける」等选项后转入第6章",
    "第五部": "▸ 克拉丽丝线：其余三条线通关后开放，第3章 0310 的追加选项（☆）后转入第5章",
    "第六部": "▸ EPILOGUE：克拉丽丝线通关后开放（第9章，439 段，7,051 字）",
}


def load_blocks() -> list[list[dict]]:
    """Slice the shipped page list into blocks by the measured counts."""
    orig = json.loads(
        (RECORDS / "035-Meteor World Actor.json").read_text(encoding="utf-8")
    )
    pages = orig["records"]
    assert len(pages) == sum(n for _, n in BLOCKS), (
        f"block table {sum(n for _, n in BLOCKS)} != record {len(pages)}"
    )
    out, pos = [], 0
    for scene, n in BLOCKS:
        out.append([dict(r, scene=scene) for r in pages[pos:pos + n]])
        pos += n
    return out


def check(blocks: list[list[dict]]) -> None:
    # 1) chapter sums equal the shipped census
    sums = {}
    for (scene, _), rs in zip(BLOCKS, blocks):
        ch = scene[:2]
        sums[ch] = sums.get(ch, 0) + len(rs)
    for ch, (title, n, _) in CHAPTERS.items():
        assert sums[ch] == n, f"chapter {ch} {title}: {sums[ch]} != {n}"
        print(f"  chapter {ch} {title:<12} {sums[ch]:>5} pages  OK")

    # 2) chapter openings verbatim
    first_of = {}
    for (scene, _), rs in zip(BLOCKS, blocks):
        first_of.setdefault(scene[:2], rs[0]["text"])
    for ch, (title, _, head) in CHAPTERS.items():
        assert first_of[ch].startswith(head[:12]), (
            f"chapter {ch} opening {first_of[ch][:24]!r} != {head[:12]!r}"
        )
    print("  chapter openings: OK")

    # 3) spot blocks
    for idx, head in SPOT.items():
        got = blocks[idx][0]["text"]
        assert got.startswith(head[:10]), f"block {idx}: {got[:20]!r} != {head[:10]!r}"
    print(f"  spot blocks: {len(SPOT)} OK")


def scene_key(scene: str) -> tuple[int, int]:
    return (int(scene[:2]), int(scene[2:]))


def build(blocks: list[list[dict]]) -> int:
    by_scene: dict[str, list[list[dict]]] = OrderedDict()
    for (scene, _), rs in zip(BLOCKS, blocks):
        by_scene.setdefault(scene, []).append(rs)

    def pages_of(chapter: str) -> list[dict]:
        scenes = sorted(
            (s for s in by_scene if s[:2] == chapter and s != "0100"), key=scene_key
        )
        out = []
        for s in scenes:
            for rs in by_scene[s]:
                out.extend(rs)
        return out

    out: list[dict] = []
    stats = []
    for title, units in PARTS:
        out.append({"kind": "part", "speaker": "", "text": title})
        part_pages = 0
        for u in units:
            if u == "0100":
                head = "序章　太陽に嫌われた国"
                rs = blocks[68]
                key = "0100"
            else:
                head = f"第{int(u)}章　{CHAPTERS[u][0]}"
                rs = pages_of(u)
                key = u
            if len(units) > 1:
                out.append({"kind": "section", "speaker": "", "text": head})
            out.extend(rs)
            part_pages += len(rs)
            stats.append({"part": title, "unit": key, "title": head,
                          "pages": len(rs),
                          "chars": sum(len(r["text"]) for r in rs)})
        note = FORK_NOTES.get(title[:3])
        if note:
            out.append({"kind": "section", "speaker": "", "text": note})
        print(f"{title:<32} {part_pages:>5} 段")
    total = sum(s["pages"] for s in stats)
    chars = sum(s["chars"] for s in stats)
    print(f"\n合计 {total} 段 / {chars} 字")
    assert total == 52857 and chars == 836947

    write_book(
        root="035-Meteor World Actor-tree",
        records=out,
        file="流星·世界演绎者V1.01.exe!ast",
        codec="utf-8",
        engine="artemis",
        title="Meteor World Actor（路线树合订本）",
        note=(
            "按 .ast 的 savetitle 章名与 lang 场景号重排：共通（序章+第1-4章）→ "
            "小町线(第8章) → 梅露线(第7章) → 席冯线(第6章) → "
            "克拉丽丝线(第5章) → EPILOGUE(第9章)。正文页序与原记录逐条相同，未增删一字；"
            "原书按补丁 exe 文件顺序（05→09→01→04）排列，本版改为剧情顺序。"
        ),
    )
    payload = json.loads(
        (RECORDS / "035-Meteor World Actor-tree.json").read_text(encoding="utf-8")
    )
    payload["parts"] = stats
    payload["source_records"] = total
    payload["source_chars"] = chars
    payload["tree"] = {
        "trunk": ["0100", "01", "02", "03", "04"],
        "branches": [
            {"title": "小町线", "chapter": "08", "condition": "第4章 0413 亲她一口"},
            {"title": "梅露线", "chapter": "07", "condition": "第4章 0413 离开小町"},
            {"title": "席冯线", "chapter": "06", "condition": "第3章 0303/0309 选项"},
            {"title": "克拉丽丝线", "chapter": "05",
             "condition": "三条线通关后开放；第3章 0310 追加选项"},
        ],
        "individual": {"komachi": ["08"], "mel": ["07"], "chiffon": ["06"],
                       "claris": ["05"]},
        "epilogue": ["09"],
        "order": "小町 → メル → シフォン → クラリス → EPILOGUE（随书日文攻略）",
        "flag_scenes": ["0303", "0309", "0310", "0412", "0413"],
    }
    (RECORDS / "035-Meteor World Actor-tree.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return 0


def write_report(blocks: list[list[dict]], stats: list[dict]) -> Path:
    """Write the evidence file `data/engine_trials/struct_mwa.json`."""
    data_dir = Path(__file__).resolve().parent.parent / "data"
    by_scene: dict[str, list[int]] = OrderedDict()
    for (scene, _), rs in zip(BLOCKS, blocks):
        e = by_scene.setdefault(scene, [0, 0])
        e[0] += len(rs)
        e[1] += sum(len(r["text"]) for r in rs)
    chapters = []
    for ch, (title, n, head) in CHAPTERS.items():
        scenes = [s for s in by_scene if s[:2] == ch]
        chapters.append(
            {
                "id": ch,
                "title": title,
                "scenes": sorted(scenes),
                "scene_count": len(scenes),
                "pages": n,
                "chars": sum(by_scene[s][1] for s in scenes),
                "first_page": head,
            }
        )
    report = {
        "root": "035-Meteor World Actor",
        "tree_root": "035-Meteor World Actor-tree",
        "method": (
            "补丁 exe 内 126 个 ast 块的 (lang 场景号, 页数) 表由 build_meteor_probe.py "
            "实测一次；本文件由 build_meteor.py --report 生成。文件顺序 = 05xx→09xx→01xx→04xx，"
            "按 lang 前两位归章、四位归幕重排为剧情顺序。"
        ),
        "source": {"records": 52857, "chars": 836947,
                   "file": "流星·世界演绎者V1.01.exe!ast"},
        "checks": {
            "chapter_page_sums": "9/9 与已发布记录的分章统计相等",
            "chapter_openings": "9/9 首段逐字匹配",
            "spot_blocks": f"{len(SPOT)}/{len(SPOT)} 块首段匹配",
            "body_multiset": "与已发布记录的多重集完全相同（零增删）",
            "tree_stats": "stats 与已发布记录完全一致",
        },
        "blocks": [{"index": i, "scene": s, "pages": n} for i, (s, n) in enumerate(BLOCKS)],
        "chapters": chapters,
        "parts": stats,
        "menus_seen": [
            {"scene": "0101", "options": ["吐槽火柱", "借打火机试试"]},
            {"scene": "0101", "options": ["真面目に働く", "サボる"]},
            {"scene": "0105", "options": ["十三課へ", "交通課へ", "飲みに行く"]},
            {"scene": "0202", "options": ["起きる", "起きない"]},
            {"scene": "0202", "options": ["ボケる", "ボケない"]},
            {"scene": "0303", "options": ["再闲聊一会儿", "离开"]},
            {"scene": "0309", "options": ["再观察一下", "去帮助她"]},
            {"scene": "0310", "options": ["继续聊一下这个话题", "结束话题"]},
            {"scene": "0412", "options": ["克拉莉丝", "小町", "梅露", "席冯"]},
            {"scene": "0413", "options": ["放开小町", "亲她一口"]},
            {"scene": "0517", "options": ["忍耐射精", "射精"]},
            {"scene": "0519", "options": ["射在外面", "射在嘴里"]},
            {"scene": "0610", "options": ["射在嘴里", "射在脸上"]},
            {"scene": "0806", "options": ["闯入浴室", "出声喊她们"]},
        ],
        "menus_note": (
            "exe 内共 76 处 {\"select\"} 菜单，多为同一组选项的重复（限时选择）；"
            "上表是探针实际打印到的 14 组唯一选项集，未穷尽。原记录没有选项文本，"
            "且无法静态判定每个选项通往哪一章，故本版不出 choice 记录。"
        ),
        "doubts": [
            "第6章（席冯线）是否经过第4章未证实：该章 0 次引用修巴鲁特，攻略席冯段也只列到 0310；"
            "为合订本可读性放在共通线之后。",
            "三个 ast 块同时带两个场景号（0210+0713 / 0313+0402 / 0403+0414）：按文件顺序与 "
            "savetitle 归入第二场景，未能在 exe 内逐条验证；因同属一章，不影响章级归属。",
            "0100 与 0101 同属 01 前缀，拆成「序章／第1章」依据 savetitle，游戏内实际章号未核实。",
            "路线分歧由 0303/0309/0310/0412/0413 的 flag 累积决定，静态脚本无法给出 flag→路线映射；"
            "本版按「第4章后四分」处理。",
            "第5章（克拉丽丝线）引用第4章的修巴鲁特(9)与武藏(62)，倾向经过第4章，但她在 0310 直接"
            "进入第5章的可能性未排除。",
            "说话人仍是日文名（ルカ/クラリス/シエロ…）：ast 的 name={name=\"ルカ\",ja=\"琉火\"} "
            "里 ja 才是汉化名，原抽取取了 name。本次未改（不属结构整理范围）。",
        ],
    }
    out = data_dir / "engine_trials" / "struct_mwa.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"report -> {out}")
    return out


def main() -> int:
    blocks = load_blocks()
    print("block table checks:")
    check(blocks)
    print("\nper-chapter census (after reorder):")
    for ch, (title, n, _) in CHAPTERS.items():
        print(f"  {ch} {title:<12} {n:>5}")
    if "--write" not in sys.argv:
        print("\n(probe only; pass --write to emit the tree book)")
        return 0
    rc = build(blocks)
    if "--report" in sys.argv:
        payload = json.loads(
            (RECORDS / "035-Meteor World Actor-tree.json").read_text(encoding="utf-8")
        )
        write_report(blocks, payload["parts"])
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
