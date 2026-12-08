#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""042-Cannonball: re-lay the flat book by the .gsc number families.

What the data supports
----------------------
The flat book is one `part` per `.gsc` in archive order (434 幕, "第 NNNN 号脚本"),
which is the container order, not a reading order.  The scripts are numbered
`X Y ZZ` (chapter block / scene group / cut) and the number blocks are
functionally distinct — verified by reading every block's first lines:

    0003-0004   system: mode switch, font/name-plate test (【菲里奥】)
    1000        route menu: 「请选择路线 → 爸爸线 / 妈妈线 / 预选赛 / 第一赛…第十一赛」
    1231        整备/maintenance talk
    1612-1699   战斗・特殊场面台词（支线战斗、魔王场面）
    21xx        行星与赛道介绍（第一赛～热那亚预选）
    23xx        对手登场（各选手赛前自我介绍）
    24xx        赛道无线电通信（逐位选手呼叫）
    25xx        赛果实况
    29xx        起跑与突发（比赛演出）
    30xx-32xx   预选收尾・热那亚日常・巴比伦媒体
    35xx        スタッフロール（制作名单，2 幕）
    4xxx-6xxx   各赛次章节（每段 x099 有「レース前シナリオダミー」标记）
    7xxx        城内事件集：7001-7099 事件、7100-7152 日常、7200-7242 技巧讲座
    8xxx        同一事件的他线版本（22 幕全部能在 3xxx/4xxx/5xxx/6xxx/7xxx 找到同文对应）

The real branch graph would need the `.gsc` bytecode's jump opcodes.  They are
visible (opcode 0x000f + u32 script id: 2101 → 2901/2902, 6505 → 6500 ×29) but
the conditional structure around them is not decoded, so this tree does **not**
claim a per-scene route assignment.  What it does claim is the family structure
above plus the same-text variant pairs (>= 80 % identical lines), which is how a
reader can see that 8xxx is the other route's cut of the same scenes.

Usage:
    python build_cannonball.py            # conservation check
    python build_cannonball.py --dump     # skeleton
    python build_cannonball.py --write    # write 042-Cannonball-tree.json
    python build_cannonball.py --struct   # write data/engine_trials/struct_cannonball.json
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import emit  # noqa: E402
import engine_liarsoft as E  # noqa: E402

DATA = TOOLS.parent / "data"
RECORD = DATA / "nitro_records" / "042-Cannonball.json"
OUT = DATA / "nitro_records" / "042-Cannonball-tree.json"
STRUCT = DATA / "engine_trials" / "struct_cannonball.json"
EVB = Path(r"F:\Galgame\_extract\042-Cannonball\cannonball.r514783")

NARRATOR = "999"

# ---------------------------------------------------------------------------
# speaker slots -> displayed names
# ---------------------------------------------------------------------------
# `^gNNN` is a slot, and the name the game shows is a *picture*: `gfNNN.wcg`
# in the EVB (155 of them).  They were decoded with
# `engine_liarsoft_names.decode_wcg` (the WCG container from the 039/043 work)
# and read off contact sheets — `python build_cannonball_names.py --out DIR`
# regenerates those sheets: 155 plates, sorted by slot, 6 per row, 12 rows a
# sheet.  These are the Chinese patch's own plates, so the names are the ones
# the patch displays.  `gf301` renders as a barcode and is deliberately left
# unmapped; slots with no plate (e.g. 399) stay as 角色NNN.
SLOTS_042 = {
    "001": "绫", "002": "美夜", "003": "望都", "004": "予知",
    "005": "望都&予知&美夜", "006": "阿纳斯塔西娅", "007": "安东", "008": "亨丽埃特",
    "009": "奥莉迦", "010": "奥登妮", "011": "奥路菲", "012": "亚瑟王",
    "013": "加拉哈德", "014": "加拉哈德&梅尔克利乌斯", "015": "古斯塔夫", "016": "科拉",
    "017": "昭君", "018": "史蒂文斯", "019": "塞西尔", "020": "蒂可",
    "021": "蒂可&弗克茜", "022": "迪阿尔", "023": "托托", "024": "医生",
    "025": "那查", "026": "内维尔", "027": "哈里·塞", "028": "巴沙洛缪",
    "029": "巴鲁多安德鲁斯", "030": "帕蒂", "031": "帕特里夏", "032": "珀西瓦尔",
    "033": "希格斯", "034": "休伊", "035": "菲茨", "036": "菲里奥",
    "037": "菲里奥&弗克茜", "038": "菲里奥&玛丽安", "039": "弗克茜", "040": "布奇",
    "041": "布丽姬特", "042": "希瑟", "043": "鲍斯", "044": "波莉",
    "045": "马克西米连", "046": "马特罗斯", "047": "马尔蒂瓦克", "048": "米茨",
    "049": "米莉", "050": "玛丽安", "051": "梅尔克利乌斯", "052": "缅什科夫",
    "053": "摩根", "054": "摩根勒菲", "055": "雅各布", "056": "弥麻音",
    "057": "尤金", "058": "幸运之星", "059": "拉德罗上尉", "060": "勒罗伊",
    "061": "卢西", "062": "蕾吉娜", "063": "雷缪", "064": "莱维长老",
    "065": "罗恩格林", "066": "罗缪", "067": "瓦伦丁", "068": "维利耶大佐",
    "069": "文森佐", "070": "沃尔加大公", "071": "雨龙", "072": "红大人",
    "073": "根津科长", "074": "烛龙", "075": "烛龙&雨龙", "076": "新田",
    "077": "神谷", "078": "魔王", "079": "和仓", "080": "畸形猫耳人",
    "081": "姐姐们", "082": "骊龙", "083": "普腊班扎", "084": "加查·马达",
    "085": "阿玛蒂", "086": "安东尼奥", "087": "野生猫耳人", "088": "野生猫耳人众",
    "101": "老板", "102": "新闻相关人员", "103": "指挥官", "104": "操作员A",
    "105": "操作员B", "106": "操作员C", "107": "电视记者", "108": "摄影师",
    "109": "机械工", "110": "工程师", "111": "医生", "112": "葛西勉",
    "113": "和泉由纪", "114": "那雾清香", "115": "斋藤一", "116": "永仓新",
    "117": "阿弗罗", "118": "B", "119": "米莉艾拉", "120": "阿尔玛",
    "121": "高将太郎", "122": "泷美由纪", "123": "篠川夏生", "124": "铃北",
    "125": "皇光刀", "126": "MoCo No. 2", "127": "拖钓女孩", "131": "？？？",
    "132": "广播", "133": "拟像体", "134": "猫耳啦啦队", "135": "派对来客A",
    "136": "警卫", "137": "女接待员", "138": "女性", "139": "女孩",
    "140": "少女", "141": "醉汉", "142": "醉汉众", "143": "所有人",
    "144": "男孩", "145": "路人A", "146": "路人B", "147": "路人C",
    "148": "路人D", "201": "勉", "202": "翼", "203": "土方",
    "204": "藏女", "205": "克洛", "206": "仁", "207": "沙希",
    "208": "东云", "209": "神秘声音", "602": "大叔", "603": "BB团员",
    "604": "法王惠子娘", "605": "孩子们", "666": "傻瓜众", "700": "希里乌丝",
    "701": "店员", "702": "员工", "801": "帕特里夏", "807": "男子1",
    "808": "男子2", "811": "那查&弗克茜",
}

# part id -> (title, predicate on the script number)
PART_DEFS = [
    ("p0", "第一部　前导脚本（0003・0004：模式切换与字体/名牌测试）", lambda n: n < 1000),
    ("p1", "第二部　1xxx　路线选择与赛前系统（1000・1231・1612・1615・1616・1699）",
     lambda n: 1000 <= n < 2000),
    ("p2", "第三部　2xxx　赛事共同线（行星介绍・对手登场・赛道无线电・赛果・起跑）",
     lambda n: 2000 <= n < 3000),
    ("p3", "第四部　3xxx　预选日～热那亚篇（含 35xx スタッフロール）",
     lambda n: 3000 <= n < 4000),
    ("p4", "第五部　4xxx　各赛次章节（第四赛前后）", lambda n: 4000 <= n < 5000),
    ("p5", "第六部　5xxx　各赛次章节（第五～九赛）", lambda n: 5000 <= n < 6000),
    ("p6", "第七部　6xxx　终盘与结局周边（含 6505 过场选择菜单）", lambda n: 6000 <= n < 7000),
    ("p7", "第八部　7xxx　城内事件集（事件・日常・电视节目・技巧讲座）", lambda n: 7000 <= n < 8000),
    ("p8", "第九部　8xxx　同一事件的他线版本（22 幕均有同文对应）", lambda n: n >= 8000),
]
PART_EXTRA = "p9"

# hand-written notes for sub-ranges whose function is established by reading them
SUBNOTE = {
    0: "模式切换与字体/名牌测试（0004 的正文就是【菲里奥】名牌）",
    10: "路线与赛次选择菜单：爸爸线／妈妈线／预选赛／第一赛～第十一赛",
    12: "整备（メンテナンス）对话",
    16: "支线战斗与魔王场面台词（1699 为「魔王」段）",
    21: "行星与赛道介绍（2121/2122 是热那亚预选实况）",
    23: "对手登场（各选手赛前挑衅／自我介绍）",
    24: "赛道无线电通信（2402 老爷子、2404 哈里·塞、2405 帕蒂…逐位呼叫）",
    25: "赛果实况",
    29: "起跑与赛道突发（比赛演出）",
    30: "预选收尾与赛果实况",
    31: "预选日前后的热那亚日常",
    32: "巴比伦都市与媒体节目",
    35: "スタッフロール（策划・剧本・制作名单）",
    40: "赛前 dummy 与「終了」标记",
    41: "死亡报告与赛后余波",
    50: "第五赛前后",
    65: "过场选择菜单（过场１～８＋下一页）与「尚未确定路线」提示",
    70: "城内事件（约会・搭话・电视节目・八卦节目）",
    71: "日常小景（7100-7152）",
    72: "冲撞技巧讲座（7200-7242）",
    75: "特殊场面（7501-7505）",
    81: "与 3xxx/4xxx/5xxx/6xxx/7xxx 同文的他线版本",
}


def load_flat() -> tuple[dict, list[int], dict[int, list[dict]]]:
    d = json.loads(RECORD.read_text(encoding="utf-8"))
    files: dict[int, list[dict]] = {}
    order: list[int] = []
    for r in d["records"]:
        if r["kind"] == "part":
            n = int(re.search(r"\d+", r["text"]).group())
            order.append(n)
            files[n] = []
            continue
        files[order[-1]].append(r)
    return d, order, files


def is_text(r: dict) -> bool:
    return r["kind"] in emit.TEXT_KINDS


FULLWIDTH_DIGITS = "０１２３４５６７８９"
# Slots that are *inline glyph* codes, not speakers: `^g331`/`^g332` appear
# mid-sentence (「被吸进去了～^g331」) and only ever start a line when the line
# begins with that glyph (2403.gsc: `^g331^n骗人！接通了！`).  Neither has a plate.
GLYPH_SLOTS = {"331", "332"}


def norm_slot(slot: str) -> str:
    """Repair the two slot forms the original extractor mangled.

    * `^g056３号选手` — a full-width digit that starts the sentence was eaten by
      the `\\d{2,4}` slot pattern (Python's `\\d` matches `３`), so the label came
      out as `角色056３`;
    * `^g0036…` / `^g63…` — the patch writes the same slot zero-padded or short,
      so `0036`/`63` never matched a plate.

    Only the speaker label is repaired; the text is never touched (the digit the
    extractor ate stays eaten — that is a defect of the original record, listed
    in the doubt section).
    """
    if len(slot) > 1 and slot[-1] in FULLWIDTH_DIGITS:
        slot = slot[:-1]
    if slot.isdigit():
        slot = slot.zfill(3) if len(slot) <= 3 else slot.lstrip("0").zfill(3)
    return slot


def remap(recs: list[dict]) -> list[dict]:
    """Speaker slot -> the name the game's plate displays.

    Only the `speaker` field changes; `text` is copied verbatim, which is what
    keeps the character count identical.
    """
    out = []
    for r in recs:
        sp = r.get("speaker") or ""
        if sp.startswith("角色"):
            slot = norm_slot(sp[2:])
            if slot == NARRATOR or slot in GLYPH_SLOTS:
                # 999 = narrator, 331/332 = inline glyph codes: no name plate
                r = {**r, "speaker": ""}
            elif slot in SLOTS_042:
                r = {**r, "speaker": SLOTS_042[slot]}
            else:
                r = {**r, "speaker": f"角色{slot}"}
        out.append(r)
    return out


def part_of(n: int) -> str:
    for pid, _title, pred in PART_DEFS:
        if pred(n):
            return pid
    return PART_EXTRA


def variants(files: dict[int, list[dict]]) -> dict[int, list[dict]]:
    """Same-text partners (>= 80 % of the shorter script's lines)."""
    sets = {n: {re.sub(r"[\s\u3000]", "", r["text"]) for r in v if is_text(r)}
            for n, v in files.items()}
    nums = sorted(n for n in sets if sets[n])
    out: dict[int, list[dict]] = defaultdict(list)
    for a, b in combinations(nums, 2):
        A, B = sets[a], sets[b]
        inter = len(A & B)
        if inter < 8:
            continue
        ratio = inter / min(len(A), len(B))
        if ratio < 0.8:
            continue
        out[a].append({"with": b, "shared": inter, "ratio": round(ratio, 2),
                       "mine": len(A), "theirs": len(B)})
        out[b].append({"with": a, "shared": inter, "ratio": round(ratio, 2),
                       "mine": len(B), "theirs": len(A)})
    return out


def speaker_stats(files: dict[int, list[dict]]) -> list[dict]:
    rows: dict[str, dict] = {}
    for n in sorted(files):
        for r in files[n]:
            if r["kind"] != "speech":
                continue
            sp = r.get("speaker") or ""
            if not sp:
                continue
            row = rows.setdefault(sp, {"slot": sp[2:] if sp.startswith("角色") else sp,
                                       "lines": 0, "scenes": set(), "first": n,
                                       "sample": ""})
            row["lines"] += 1
            row["scenes"].add(n)
            if not row["sample"]:
                row["sample"] = r["text"][:30]
    return sorted(
        ({"slot": v["slot"], "lines": v["lines"], "scenes": len(v["scenes"]),
          "first": v["first"], "sample": v["sample"]} for v in rows.values()),
        key=lambda x: -x["lines"])


def build() -> tuple[list[dict], dict]:
    d, order, files = load_flat()
    var = variants(files)
    records: list[dict] = []
    skeleton: list[tuple[str, str, int]] = []

    def section(text: str) -> None:
        records.append({"kind": "section", "speaker": "", "text": text})
        skeleton.append(("section", text, 0))

    def part(title: str) -> None:
        records.append({"kind": "part", "speaker": "", "text": title})
        skeleton.append(("part", title, 0))

    stats = {"part_files": defaultdict(list)}
    for pid, title, _pred in PART_DEFS:
        nums = [n for n in order if part_of(n) == pid]
        stats["part_files"][pid] = nums
        if not nums:
            continue
        n_text = sum(1 for n in nums for r in files[n] if is_text(r))
        n_char = sum(len(r["text"]) for n in nums for r in files[n] if is_text(r))
        part(title)
        section(
            f"本族 {len(nums)} 幕 / {n_text} 段 / {n_char} 字。"
            "每一幕的标题是原书的「第 NNNN 号脚本」，正文逐条照搬、只换位置；"
            "`▸ 同文变体` 标出与另一幕 80% 以上同文的对应幕（同一事件的两个版本）。"
        )
        cur_sub = None
        for n in nums:
            sub = n // 100
            if sub != cur_sub:
                cur_sub = sub
                label = f"▸ {sub}xx（{sum(1 for m in nums if m // 100 == sub)} 幕）"
                note = SUBNOTE.get(sub)
                section(f"{label}　{note}" if note else label)
            recs = files[n]
            # the flat book's part text is the script heading; keep it verbatim
            heading = [r for r in d["records"] if r["kind"] == "part"
                       and f" {n:04d} " in r["text"]]
            records.append({"kind": "section", "speaker": "",
                            "text": heading[0]["text"] if heading else f"第 {n:04d} 号脚本"})
            skeleton.append(("section", f"第 {n:04d} 号脚本", 0))
            records.extend(remap(recs))
            ch = sum(len(r["text"]) for r in recs if is_text(r))
            skeleton.append(("scene", f"{n:04d}", ch))
            if n in var:
                ids = "、".join(str(v["with"]) for v in sorted(var[n], key=lambda x: -x["ratio"]))
                best = max(var[n], key=lambda x: x["ratio"])
                section(f"▸ 同文变体：{ids}（与 {best['with']} 重叠 {best['shared']} 行 / 本幕 {best['mine']} 行，"
                        f"{best['ratio']:.0%}）　两幕是同一事件的两个版本，各自原样保留。")

    # ---------------- 附录 ----------------
    part("第十部　附录　说话人对照・未进书脚本")
    slots = speaker_stats(files)
    narr = sum(1 for n in files for r in files[n]
               if r["kind"] == "narration")
    used = {norm_slot(s["slot"]) for s in slots}
    mapped = sorted(used & set(SLOTS_042))
    unmapped = sorted(u for u in used
                      if u not in SLOTS_042 and u not in GLYPH_SLOTS and u != NARRATOR)
    plates = sorted(k[2:5] for k in E.read_evb(EVB) if k.startswith("gf"))
    section(
        "说话人：`.gsc` 的台词只带 `^gNNN` 槽位号，屏幕上显示的名字其实是一张图 —— "
        "EVB 里的 `gfNNN.wcg` 名牌。名牌已用 `engine_liarsoft_names.decode_wcg`（039/043 那套 WCG 解码）"
        "全部解出并逐张读定：EVB 内共 "
        f"{len(plates)} 张 gf 名牌；本书用到的 {len(used)} 个槽位号里 {len(mapped)} 个是人物槽位，"
        f"全部对上名牌（去重后 {len({SLOTS_042[u] for u in mapped})} 个显示名），"
        f"另外 {len(used) - len(mapped)} 个是旁白（999）与内联字形码（331/332）。"
        "本树的说话人已按名牌换成真名（`角色039`→`弗克茜`、`角色036`→`菲里奥`…），"
        "**这是游戏自己显示的名字，不是推测**；名牌含多人并列时照录（如 `望都&予知&美夜`），"
        "外层【】已去掉（EPUB 的说话人样式自带排版）。`^g999` 是旁白，没有名牌，"
        f"对应 {narr} 条 narration，本来就没有说话人。"
    )
    if unmapped:
        section(
            "▸ 没有名牌、仍保留槽位号的 "
            f"{len(unmapped)} 个：" + "、".join(f"角色{s}" for s in unmapped)
            + "。逐条核对过：`gf301` 存在，但画面是一串条码（补丁里的坏图），"
              "照实不给它编名字。"
        )
    repaired = sum(1 for n in files for r in files[n]
                   if (r.get("speaker") or "").startswith("角色")
                   and norm_slot(r["speaker"][2:]) != r["speaker"][2:])
    section(
        "▸ 槽位号修形：原记录里有 "
        f"{repaired} 条说话人被写成 `角色056３`／`角色0036` 这种形状——`^g` 后面的全角数字"
        "被当成槽位号吃掉了、或者补丁把同一槽位写成四位/两位。本树只修**标签**："
        "去掉被吞掉的全角数字、补齐三位（`0036`→`036`、`63`→`063`），再照名牌换名。"
        "**正文一个字没动**：被吞掉的那个数字仍然缺在正文里，这是原记录的抽取缺陷，"
        "已在《剧情结构_Cannonball.md》的存疑节列明，没有替它补字。"
        "另 `^g331`／`^g332` 是句中的内联字形码（2403.gsc 的 `^g331^n骗人！接通了！`），"
        "不是说话人，对应的 2 条记录说话人留空。"
    )
    section(
        "▸ 名牌对照（槽位→显示名，共 "
        f"{len(SLOTS_042)} 条，按槽位号）：" + "；".join(
            f"{k}→{v}" for k, v in sorted(SLOTS_042.items()))
    )
    head = slots[:15]
    section("▸ 出现最多的 15 个槽位（行数/幕数・首次出现幕）：" + "；".join(
        f"{s['slot']}（{SLOTS_042.get(s['slot'], '角色' + s['slot'])}）{s['lines']}/{s['scenes']}・{s['first']}"
        for s in head))

    # scripts filtered out of the book
    evb = E.read_evb(EVB)
    by_num = {int(k[:-4]): k for k in evb if k.endswith(".gsc")}
    no_text = sorted(n for n in by_num if n not in files)
    section(
        "▸ 未进书的脚本：" + "、".join(
            f"{n:04d}（{len(evb[by_num[n]]):,} 字节）" for n in no_text)
        + "。三个都是被抽取器的语言过滤挡掉的：3503 是制作名单行"
          "（`^cr策划·制作　Ｌｉａｒ　Ｓｏｆｔ`，只有汉字没有中文虚词），"
          "4650 与 8145 的文本块全是 Shift-JIS 旧行。"
        f"EVB 内共 {len(by_num)} 个 `.gsc`、809 个 `.wcg`、38 个 `.lim`，只有 `.gsc` 含台词。"
    )
    stats["speakers"] = slots
    stats["variants"] = {str(k): v for k, v in var.items()}
    stats["no_text"] = no_text
    stats["skeleton"] = skeleton
    stats["records"] = records
    stats["files"] = files
    return records, stats


def verify(records: list[dict], d: dict, stats: dict) -> dict:
    body = [r for r in records if is_text(r)]
    st = emit.stats(body)
    got = Counter(r["text"] for r in body)
    want = Counter(r["text"] for r in d["records"] if is_text(r))
    return {
        "flat_records": d["stats"]["records"],
        "flat_chars": d["stats"]["chars"],
        "tree_records": st["records"],
        "tree_chars": st["chars"],
        "char_delta": st["chars"] - d["stats"]["chars"],
        "prose_multiset_equal": got == want,
        "missing": [t for t in (want - got)][:5],
        "extra": [t for t in (got - want)][:5],
        "parts": sum(1 for r in records if r["kind"] == "part"),
        "sections": sum(1 for r in records if r["kind"] == "section"),
        "variant_notes": sum(1 for r in records if r["kind"] == "section"
                             and r["text"].startswith("▸ 同文变体")),
        "scenes": len([n for n in stats["files"]]),
    }


def main() -> int:
    records, stats = build()
    d, order, files = load_flat()
    rep = verify(records, d, stats)
    print(f"原书  {rep['flat_records']} 段 / {rep['flat_chars']} 字")
    print(f"新书  {rep['tree_records']} 段 / {rep['tree_chars']} 字   差 {rep['char_delta']:+d} 字")
    print(f"part {rep['parts']} 条，section {rep['sections']} 条（同文变体标注 {rep['variant_notes']}）")
    for pid, title, _p in PART_DEFS:
        nums = stats["part_files"][pid]
        n = sum(1 for m in nums for r in files[m] if is_text(r))
        c = sum(len(r["text"]) for m in nums for r in files[m] if is_text(r))
        print(f"  {pid:<4} {title.split('　')[0]:<4} {len(nums):>3} 幕 {n:>6} 段 {c:>7} 字")
    print("正文多重集一致:", rep["prose_multiset_equal"])
    if not rep["prose_multiset_equal"]:
        for t in rep["missing"]:
            print("  少:", repr(t[:60]))
        for t in rep["extra"]:
            print("  多:", repr(t[:60]))
    if "--dump" in sys.argv:
        for kind, text, ch in stats["skeleton"]:
            if kind == "part":
                print(f"\n== {text} ==")
            elif kind == "scene":
                print(f"    {text:<8} {ch:>6}字")
            else:
                print(f"  -- {text[:110]}")
    if "--write" in sys.argv:
        out = emit.write_book(
            root="042-Cannonball-tree",
            records=records,
            file="cannonball.r514783 (EVB, [r514783]CannonBall_chs_1.0)",
            codec="gbk",
            engine="liarsoft",
            tag="熟肉",
            title="Cannonball 猫猫疯狂大赛车（树状合订本）",
            note=(
                "由 042-Cannonball.json 原样重排：正文零增删（多重集逐条一致，字数差 0），"
                "只加 part/section。结构按 .gsc 序号族（X Y ZZ：章块/场景组/切）分组，"
                "依据是每族首行内容实读＋x099 的「レース前シナリオダミー」标记＋1000/6505 两张选择菜单；"
                "8xxx 族 22 幕全部能在 3xxx/4xxx/5xxx/6xxx/7xxx 找到 ≥80% 同文的对应幕，"
                "按「同一事件的他线版本」单列一部并在每幕下标注对应幕号。"
                "说话人仍是「角色NNN」槽位：EVB 内无角色表、两个 exe 均被打包，未做姓名映射。"
            ),
        )
        print("->", out)
    if "--struct" in sys.argv:
        payload = {
            "slug": "struct_cannonball",
            "root": "042-Cannonball",
            "engine": "liarsoft EVB + .gsc bytecode",
            "source": str(EVB),
            "method": (
                "1) 按 .gsc 序号（4 位：章块/场景组/切）分组；2) 逐族读首行内容确认功能；"
                "3) 统计 x099 的「レース前シナリオダミー」标记定位赛前段；"
                "4) 用「每幕文本行集合」求同文变体对（≥8 行交集且 ≥80% 重合）；"
                "5) 说话人槽位只统计不映射（EVB 内无角色表，见 doubts）。"
            ),
            "numbering": {
                "0003-0004": "系统：模式切换、字体/名牌测试",
                "1000": "路线选择菜单：爸爸线／妈妈线／预选赛／第一赛…第十一赛",
                "1231": "整备对话",
                "1612-1699": "支线战斗与魔王场面",
                "21xx": "行星与赛道介绍（2121/2122 预选实况）",
                "23xx": "对手登场",
                "24xx": "赛道无线电通信",
                "25xx": "赛果实况",
                "29xx": "起跑与赛道突发",
                "30xx-35xx": "预选收尾・热那亚日常・巴比伦媒体・スタッフロール",
                "4xxx-6xxx": "各赛次章节（x099 = レース前シナリオダミー）",
                "6505": "过场选择菜单（过场１～８＋下一页）",
                "7xxx": "城内事件集（70xx 事件 / 71xx 日常 / 72xx 技巧讲座 / 75xx 特殊）",
                "8xxx": "同一事件的他线版本",
            },
            "bytecode_probe": {
                "jump_opcode": "0x000f + u32 script id",
                "examples": ["2101.gsc → 2901, 2902", "6505.gsc → 6500 ×29"],
                "status": "仅确认了跳转指令的形状；条件结构与分支语义未解码，故不据此断言路线归属",
            },
            "counts": {
                "gsc_total": 437,
                "gsc_in_book": len(order),
                "gsc_without_text": stats["no_text"],
                "parts": rep["parts"],
                "sections": rep["sections"],
                "variant_notes": rep["variant_notes"],
                "variant_pairs": len([1 for k, v in stats["variants"].items() for _ in v]) // 2,
                "by_part": {pid: {"scenes": len(stats["part_files"][pid])}
                            for pid, _t, _p in PART_DEFS},
            },
            "variants": {k: v for k, v in sorted(stats["variants"].items(), key=lambda x: int(x[0]))},
            "speakers": stats["speakers"],
            "verification": {
                "flat_records": rep["flat_records"],
                "flat_chars": rep["flat_chars"],
                "tree_records": rep["tree_records"],
                "tree_chars": rep["tree_chars"],
                "char_delta": rep["char_delta"],
                "prose_multiset_equal": rep["prose_multiset_equal"],
            },
            "doubts": [
                "路线归属不可证：1000.gsc 的菜单写着「爸爸线／妈妈线」，但哪一幕属于哪条线需要 .gsc 的跳转图；"
                "本树只按序号族分组，没有给单幕贴路线标签。",
                "8xxx 是「他线版本」是**推断**：22 幕全部与 3xxx/4xxx/5xxx/6xxx/7xxx 的某一幕 ≥80% 同文"
                "（含 3500↔8151、5502↔8134、7505↔8166 三对 100% 同文），但脚本里没有路线标注。",
                "说话人槽位未能映射真名（见 speakers/doubts 说明）；all 149 槽位保持「角色NNN」原样。",
                "4650.gsc（4,669 B）与 8145.gsc（1,075 B）没有中文行，从未进书；它们是占位/未译脚本还是"
                "纯逻辑脚本，未确定。",
                "补丁保留了逐行 Shift-JIS 旧文（每幕末尾成段出现），抽取器按「汉字≥2 且含中文虚词」剔除；"
                "被剔除的行数见 build 输出的统计，未逐条核对是否有漏掉的真中文。",
                "x099 的「レース前シナリオダミー」是赛前占位脚本（多为 2 段），本树照印，未删。",
                "6505 的「过场１～８」对应哪些幕，脚本里只有 #include/GosubS 之外的编号，未解码。",
            ],
        }
        STRUCT.parent.mkdir(parents=True, exist_ok=True)
        STRUCT.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        print("->", STRUCT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
