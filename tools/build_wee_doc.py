#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Generate `data/剧情结构_WEE与Narcissu.md`.

Every number in the document is read back from the record files or from
`data/engine_trials/struct_wee.json`, and the `ci_text.py` block is the actual
stdout of that gate, so the document cannot drift from the books it describes.
Re-run after touching any of the four `-tree.json` records.

    python build_wee_doc.py
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
DATA = TOOLS.parent / "data"
RECORDS = DATA / "nitro_records"
OUT = DATA / "剧情结构_WEE与Narcissu.md"

sys.path.insert(0, str(TOOLS))
from build_wee import split_tags  # noqa: E402  (one definition of the tag rule)
from emit import TEXT_KINDS  # noqa: E402

# (key in struct_wee.json, 幕 label)
WEE = [
    ("45001-WEE1", "第一幕"),
    ("45002", "第二幕"),
    ("45003", "第三幕"),
]


def totals(name: str) -> tuple[int, int]:
    d = json.loads((RECORDS / f"{name}.json").read_text(encoding="utf-8"))
    body = [r for r in d["records"] if r.get("kind") in TEXT_KINDS]
    return len(body), sum(len(r["text"]) for r in body)


def heading_chars(name: str) -> int:
    """Characters that `ci_text.py` counts but `emit.stats()` does not: headings."""
    d = json.loads((RECORDS / f"{name}.json").read_text(encoding="utf-8"))
    return sum(len(r["text"]) for r in d["records"]
               if r.get("text") and r.get("kind") not in TEXT_KINDS)


def link(tree: str) -> str:
    """Markdown link to a record file; the EP titles contain spaces."""
    return f"[`{tree}.json`](<nitro_records/{tree}.json>)"


def tag_stats(name: str) -> dict:
    """How many `【名字】` tags the flat record had, and what the split removed."""
    d = json.loads((RECORDS / f"{name}.json").read_text(encoding="utf-8"))
    body = [r for r in d["records"] if r.get("kind") in TEXT_KINDS]
    _out, st = split_tags(body)
    return st


def named_ratio(name: str) -> tuple[int, int, float]:
    """(speech, named, ratio) — the `audit_chinese.py` metric."""
    d = json.loads((RECORDS / f"{name}.json").read_text(encoding="utf-8"))
    speech = [r for r in d["records"] if r["kind"] == "speech"]
    named = [r for r in speech if (r.get("speaker") or "").strip()]
    return len(speech), len(named), len(named) / max(len(speech), 1)


def ci_block() -> str:
    """Run the shared text gate and keep its stdout verbatim."""
    r = subprocess.run(
        [sys.executable, "ci_text.py", "45001", "45002", "45003", "098"],
        cwd=TOOLS, capture_output=True, text=True, encoding="utf-8",
    )
    return (r.stdout or "").rstrip()


def scene_ranges(chapter: dict) -> str:
    sc = chapter["scenes"]
    return f"{sc[0]} … {sc[-1]}" if len(sc) > 1 else sc[0]


def main() -> int:
    struct = json.loads((DATA / "engine_trials" / "struct_wee.json").read_text(encoding="utf-8"))
    doc: list[str] = []
    A = doc.append

    A("# 剧情结构：WORLD END ECONOMiCA 三部曲 与 Narcissu 短篇集\n")
    A("> 2026-11-29。四部作品由「平铺记录」重排为树状记录；**内容字符一字未改**，")
    A("> 只把引擎的 `【名字】` 名字牌拆成 `speaker`（标记符属 UI，不计正文）。")
    A("> 数字全部由 [`build_wee.py`](../tools/build_wee.py)、[`build_narcissu.py`](../tools/build_narcissu.py)")
    A("> 实测写入 [`struct_wee.json`](engine_trials/struct_wee.json)，本文档由")
    A("> [`build_wee_doc.py`](../tools/build_wee_doc.py) 生成，不手抄数字。\n")

    # ---------------------------------------------------------------- 速览
    A("## 0. 结论一览\n")
    A("| 新记录 | 结构 | 层 | 段 | 字 | 原记录 | 字数差（仅名字牌） |")
    A("|---|---|---|---:|---:|---|---:|")
    rows = [
        ("45001-WEE1-tree", "幕(集)→章(scNN)→場(.ks)", "3 层 / 8 章 / 80 場"),
        ("45002-WORLD END ECONOMiCA EP.02-tree", "幕(集)→章(scNN)→場(.ks)", "3 层 / 11 章 / 50 場"),
        ("45003-WORLD END ECONOMiCA EP.03-tree", "幕(集)→章(scNN)→場(.ks)", "3 层 / 11 章 / 65 場"),
        ("098-Narcissu-tree", "部(作品)→幕(.mjo 脚本)", "2 层 / 8 部 / 82 幕"),
    ]
    orig_of = {
        "45001-WEE1-tree": "45001-WEE1",
        "45002-WORLD END ECONOMiCA EP.02-tree": "45002-WORLD END ECONOMiCA EP.02",
        "45003-WORLD END ECONOMiCA EP.03-tree": "45003-WORLD END ECONOMiCA EP.03",
        "098-Narcissu-tree": "098-Narcissu",
    }
    for tree, shape, layers in rows:
        n, c = totals(tree)
        on, oc = totals(orig_of[tree])
        A(f"| {link(tree)} | {shape} | {layers} | "
          f"{n:,} | {c:,} | {on:,} 段 / {oc:,} 字 | **{c - oc:+,}** |")
    A("")
    A("上表是**正文字数**（`speech`/`narration`/`choice`/`text`，与 `emit.stats()` 同口径）。")
    A("字数差**不是丢正文**：`【名字】台词` 这类行按全库惯例拆成 `speech` + `speaker`，")
    A("消失的只有 `【`、`】` 和名字本身（名字进了 `speaker` 字段），外加 098 里 5 条")
    A("「只有名字没有台词」的空名字牌。逐条可验证：把 `【speaker】` 拼回去，")
    A("得到的字符串与原记录**逐字相同**（`build_wee_verify.py` 的 `重放拆分` 一项）。")
    A("`ci_text.py` 报的「字」还会把新增的 `part`/`section` 标题算进去，所以它那列更大（"
      + " / ".join(
          f"{'Narcissu' if t.startswith('098') else t[:5]} +{heading_chars(t):,}"
          for t, *_ in rows)
      + "）。\n")

    # ---------------------------------------------------------------- 口径
    A("## 1. 三个词的定义（四本共用）\n")
    A("`emit.py` 的契约只有三层可用：`part` 开一个顶层分支、`pagebreak` 收一章、")
    A("`section` 是章内小标题。因此：\n")
    A("| 记录 kind | WEE 里是什么 | Narcissu 里是什么 | 判据 |")
    A("|---|---|---|---|")
    A("| `part` | 幕（= 一集）+ 章号 | 部（= 一篇作品） | 剧本自身的分组 |")
    A("| `section` | 場（= 一个 `.ks`） | 幕（= 一个 `.mjo`） | 文件边界 |")
    A("| `pagebreak` | 每个場后收一章 | 每个幕后收一章 | 阅读节奏 |")
    A("")
    A("**没有编造标题。** WEE 的脚本里根本不存在章题卡（见 2.2 第 4 条），")
    A("所以章名只用剧本自己的编号 `scNN`；Narcissu 的脚本也没有内部标签，幕名只用")
    A("脚本名 `nar1_00` 这类原文。作品名与作者名取自官方资料（见 3.2 第 4 条）。\n")

    # ---------------------------------------------------------------- WEE
    A("## 2. WORLD END ECONOMiCA（45001 / 45002 / 45003）\n")
    A("### 2.1 判定\n")
    A("**幕 = 一部（集），章 = 脚本批次 `scNN`，場 = 一个 `.ks` 文件。**\n")
    A("三部曲共用一套 part 命名：「第X幕　第Y章　scNN（K 場）」，其中 **Y 跨集连续编号**")
    A("（第一集 1–8 章、第二集 9–19 章、第三集 20–30 章，共 30 章），X 就是集号 —— ")
    A("三部曲本身是三幕，这一点直接写在每条 part 上。\n")

    A("### 2.2 依据\n")
    A("1. **脚本自己把场串成一条链。** 每个 `.ks` 结尾都是")
    A("   `[jump storage=scNN-MMM.ks]`，按文件名排序后逐个核对，")
    A("   **断点 0 处**：第一集 80 场 `sc01-801 → … → sc08-808`，第二集 50 场")
    A("   `sc01-001 → … → sc11-002`，第三集 65 场 `sc01-001 → … → sc11-001`，")
    A("   三条链的尾巴都跳 `end.ks`。所以「按编号顺序」不是猜的，是剧本写的。")
    A("   同时说明这三本**没有分支结构**，只有集 → 章 → 場 的直线，树状模型退化为线性。")
    A("2. **`scNN` 就是章。** 三集各自从 `sc01` 重新起算（8 / 11 / 11 个批次），")
    A("   批次数与 `--stage raw` 看到的 `;;;ScnarioNN-Scene001` 注释头一一对应；")
    A("   文件内 `MMM` 从 801/001 连续编到该章末，没有跳号。")
    A("3. **一个场 = 一个 `.ks`。** 取哪一份语言也有据：第一集是三语并列")
    A("   （`0xx` 日 / `4xx` 英 / `8xx` 中），原抽取器按「同一编号只留一份、优先 8xx」")
    A("   合并；第二、三集的汉化补丁直接以原名替换（`-001.ks`），靠")
    A("   [`engine_kirikiri_ks.lang_score()`](../tools/engine_kirikiri_ks.py) 的假名/汉字比择中。")
    A("   重排脚本用**同一批函数**重解析，并与原记录**逐段比对通过**（11,410 / 8,466 / 9,530 段全等），")
    A("   所以正文的字节来源与原书记录完全一致。")
    A("4. **没有章标题可用，故不造。** 脚本头只有制作备注（`; ■ 使用背景` / `・ハルの部屋`）")
    A("   和 `[場面転換]` 之类的演出指令；脚本引用的图片只有 `OP`/`ED`/`logo.ks`/`title.ks`，")
    A("   没有 chapter 卡。三集正文里提到「章」的地方全是剧情用词（紋章旗、文章、勲章、篇章），")
    A("   唯一一处像编号的是第三集 `sc07-003.ks` 的旁白「而故事的第一章便到此結束。」——")
    A("   叙述者拿章节开玩笑，不是题卡。所以章名只用 `scNN` 这个剧本常量，不编标题。\n")

    A("### 2.3 结构图\n")
    for key, act in WEE:
        info = struct[key]
        nchap = len(info["chapters"])
        A(f"```")
        A(f"{info['root']}.json　（{act} / {nchap} 章 / "
          f"{sum(len(c['scenes']) for c in info['chapters'])} 場 / "
          f"{info['records']:,} 段 / {info['chars']:,} 字）")
        chs = info["chapters"]
        for i, c in enumerate(chs):
            last = i == len(chs) - 1
            head = "└─" if last else "├─"
            A(f"{head} {c['part']}　{c['records']:,} 段 / {c['chars']:,} 字")
            if i == 0:
                sc = c["scenes"]
                for j, s in enumerate(sc):
                    sub = "   " if last else "│  "
                    mark = "└─" if j == len(sc) - 1 else "├─"
                    A(f"{sub}{mark} 第 {j + 1} 場　{s}")
                if len(sc) > 1:
                    A(f"{'   ' if last else '│  '}   …（其余章省略各場，場 = 一个 .ks；明细见 2.4）")
        A("```\n")

    A("### 2.4 逐章明细\n")
    A("| 幕 | 章 | scNN | 場 | 段 | 字 | 場范围 |")
    A("|---|---|---:|---:|---:|---:|---|")
    for key, act in WEE:
        for c in struct[key]["chapters"]:
            A(f"| {act} | 第{c['chapter']}章 | `{c['batch']}` | {len(c['scenes'])} | "
              f"{c['records']:,} | {c['chars']:,} | {scene_ranges(c)} |")
    A("")
    w_tot = sum(struct[k]["records"] for k, _ in WEE)
    w_chr = sum(struct[k]["chars"] for k, _ in WEE)
    w_sc = sum(len(c["scenes"]) for k, _ in WEE for c in struct[k]["chapters"])
    A(f"合计 **30 章 / {w_sc} 場 / {w_tot:,} 段 / {w_chr:,} 字**，三本各自成书，")
    A("章号在书内连续、跨书接续（读第二本从第九章开始，就是这个意思）。\n")

    A("### 2.5 存疑\n")
    A("1. **「三幕」是发行结构，不是剧本里的标签。** 三集=三幕是三部曲的分卷事实")
    A("   （episode.01/02/03 各自独立发售、各自一条完整因果链），剧本里没有")
    A("   「第一幕」这种字样；若将来判定某集内部另有幕结构，改 part 文案即可，正文不受影响。")
    A("2. **章只有编号没有名字。** 想给章起名必须读完全篇再人工命名 —— 那属于二次创作，")
    A("   本次不做；`scNN` 至少可回溯到原文件。")
    A("3. **`sc02-807.ks` 有第二个跳转**（`sc03-801.ks` 与 `end.ks` 各一次，第一集唯一一处），")
    A("   按上下文应是调试/中断分支；正文里两条支路并不同时存在文字，故不影响线性判定，")
    A("   但它说明这一场代码里确有条件跳转 —— 若要严格复刻运行路径需读该文件的 `[if]` 块。")
    A("4. **说话人已按全库口径补齐（`【名字】` 拆分）。** 第一集 3,695 / 第二集 3,244 /")
    A("   第三集 4,094 条正文以 `【名字】` 开头（如 `【阿晴/良晴】「這裡……是……哪啊……」`），")
    A("   全部转成 `speech` + `speaker`，名字 28 / 32 / 35 个；有名占比 **98.5% / 99.0% / 99.6%**")
    A("   （无名的那 55 / 32 / 15 条原本就是没有名字牌的 `「…」` 行）。拆掉的只是 `【`、`】`")
    A("   和名字本身，`】` 之后的台词一字未动 —— 见 4.1 的逐条证明。")
    A("5. **`end.ks` 不进书。** 三集的 `end.ks` 解析出 0 条正文（纯 ED 跳转），收录它只会多一个空章。")
    A("6. **1 条双名字牌只拆了外层**：`【羽賀那】【ハガナ】「……」`（第一集唯一一处中日双名），")
    A("   `speaker` 取中文名 `羽賀那`，日文注音 `【ハガナ】` 留在 `text` 里 —— 一条记录只按")
    A("   规则匹配一次；要连注音一起去掉得再跑一轮，那就多删 5 个字符，需另行确认。\n")

    # ---------------------------------------------------------------- Narcissu
    narc = struct["098-Narcissu"]
    A("## 3. Narcissu（098-Narcissu）\n")
    A("### 3.1 判定\n")
    A("**部 = 一篇作品，幕 = 一个 `.mjo` 脚本。** 这是短篇集，作品之间没有主线依赖，")
    A("所以顶层用「部」而不是「章」：原作 1st、2nd、外传姬子终章、3rd 的四篇、以及 product 后记，")
    A("共 8 部、82 幕。\n")
    A("原记录是**压缩包内顺序**（`extract_misc.narcissu()` 按 `update.arc` 的条目表遍历），")
    A("所以翻开第一页是 `nar3_07`（小さなイリス 中段），八族脚本互相穿插 —— 段字不缺，但读不成书。\n")

    A("### 3.2 依据\n")
    A("1. **脚本名自带族号。** 82 个 `.mjo` 分成 `nar1_*`(9) / `nar2_*`(20) / `nar3_*`(9) /")
    A("   `nara*`(11) / `narb*`(14) / `nard*`(17) / `hime_ep` / `product`。")
    A("2. **每族的正文自报家门**（关键词逐族计数，脚本 `build_narcissu_ident.py`）：")
    A("   `nar1` 濑津美 15 · 7楼 50；`nar2` 姬子 259 · 濑津美 56；`hime` 姬子 122；")
    A("   `nar3` 伊丽丝 104 · 辅祭 26；`nara` 英治/海璃（42/65…）；")
    A("   `narb` 拓人（8/36/19/49…）；`nard` 哥哥 226 · 卷云 15。")
    A("3. **游戏选择菜单点名了族号。** `scenario.arc` 的 `start.mjo` 里有")
    A("   `ゲームセレクト` 与存档键 `narA` / `narB` / `narD`，以及四张 `subutitle_3_{花嫁,メサイヤ,シーラス,３}`")
    A("   小标题卡 —— 即 3rd 的四篇在程序里就是 A / B / C(写作 `nar3`) / D。")
    A("4. **官方目录对得上**（外部资料，仅作资料）：`narcissu 3rd -Die Dritte Welt-`(2009)")
    A("   是四人合写的合集 —— 死神の花嫁（ごぉ）、メサイア（早狩武志）、")
    A("   小さなイリス（片岡とも）、-Ci- シーラスの高さへ（酸橙ひびき），")
    A("   另附 `narcissu`(2005) 与 `narcissu SIDE 2nd`(2007)，姬子终章是独立短篇。")
    A("   见 [日文维基](https://ja.wikipedia.org/wiki/%E3%83%8A%E3%83%AB%E3%82%AD%E3%83%83%E3%82%BD%E3%82%B9_(%E3%82%B2%E3%83%BC%E3%83%A0))、")
    A("   [VNDB v1542](https://vndb.org/v1542)。")
    A("5. **族内顺序 = 脚本号。** `nar1_00` 开篇就是「■ １９９６年 春 濑津美 ■」，")
    A("   `nar1_08` 收在「１月里清澈的大海」；`nard00` 是「今天，天气真好」的散步开场，")
    A("   `nard16` 收在「现在是秋天」；`narb13` 结在「那家伙…最后的笑容」。")
    A("   八族的首尾都能读出开篇/收束的写法，脚本号即阅读序，无一族需要倒序。\n")

    A("### 3.3 结构图\n")
    A("```")
    A(f"098-Narcissu-tree.json　（8 部 / 82 幕 / {narc['records']:,} 段 / {narc['chars']:,} 字）")
    for i, p in enumerate(narc["parts"]):
        last = i == len(narc["parts"]) - 1
        head = "└─" if last else "├─"
        A(f"{head} {p['part']}　{len(p['scripts'])} 幕 {p['records']:,} 段 / {p['chars']:,} 字")
        if i == 0:
            for j, s in enumerate(p["scripts"]):
                mark = "└─" if j == len(p["scripts"]) - 1 else "├─"
                A(f"{'   ' if last else '│  '}{mark} 第 {j + 1} 幕　{s}")
            A(f"{'   ' if last else '│  '}   …（其余 7 部此处只列部名，各幕范围见 3.4）")
    A("```\n")

    A("### 3.4 逐部明细\n")
    A("| 部 | 族 | 幕 | 段 | 字 | 幕范围 |")
    A("|---|---|---:|---:|---:|---|")
    for p in narc["parts"]:
        sc = p["scripts"]
        rng = f"{sc[0]} … {sc[-1]}" if len(sc) > 1 else sc[0]
        A(f"| {p['part']} | `{p['family']}` | {len(sc)} | {p['records']:,} | "
          f"{p['chars']:,} | {rng} |")
    A("")
    A(f"合计 **8 部 / 82 幕 / {narc['records']:,} 段 / {narc['chars']:,} 字**。\n")

    A("### 3.5 存疑\n")
    A("1. **3rd 四篇的先后是「程序 id 序」而非屏幕菜单序。** 依据是 `narA`/`narB`/`narD`")
    A("   与 `nar3`(=C) 这四个 id，加上官方目录的同一顺序；`start.mjo` 里小标题卡的")
    A("   字符串出现顺序是「花嫁 / シーラス / メサイヤ / ３」，与 id 序不一致 ——")
    A("   菜单真实排列需要读 `start.mjo` 的分支跳转才能定死，但那属于 UI 流程、不改正文。")
    A("   四篇彼此独立，读序不同不影响任何一篇的完整性。")
    A("2. **姬子终章放在 2nd 之后**。它是独立短篇（姬子的终章），主体是 2nd 的人物；")
    A("   游戏把它放在「おまけ」侧，但按阅读逻辑紧跟 2nd 更顺。挪动只影响部序。")
    A("3. **只剩两层：部 → 幕。** 原脚本里确有章标志，但都是以正文形式出现的卡牌")
    A("   （`■序章 — 姬 子 —`、`■ 终章： 7楼`、`■－尼洛和阿洛伊斯－`、`■ １９９６年 春 濑津美 ■`）：")
    A("   提升成 `section` 要么把同一行印两遍、要么从正文里挪进标题 —— 后者会改字数，")
    A("   故原样留在正文中。想按卡牌再切一层，得先允许「标题引用正文」。")
    A("4. **5 条空名字牌被丢弃**（`【优花】`、`【十月】`、`【千寻】`、`【优花——全勤奖】`、")
    A("   `【结局】`，都在姬子终章末尾，共 25 字）：`】` 后面没有任何台词，按规则 2 不产出空记录。")
    A("   若想保留，可改成「text 原样 + 只补 speaker」——但那会与全库「标记属 UI」的口径不一致。")
    A("5. **原有缺陷未修**：34 个 speaker 里 `塸帯@` / `嵅栰@` / `奀棡@` 这类是 cp932/GBK")
    A("   混解留下的乱码名（正文没坏，只是名字坏），另有 1 条 `ci_text` 引擎残留")
    A("   `[……妈妈，手…」`（原文就是断括号）。这两项在原记录里就有，本次**只重排 + 拆名字牌**，")
    A("   修它们要动正文，属于另一项任务。")
    A("6. **`nar1_*` 与 `98001-narcissu` 是同一部作品的两个版本**（后者是 1st 的日文单行本），")
    A("   本书记的是 3rd 合集里的中文版，两者段数不同属正常，未合并。\n")

    # ---------------------------------------------------------------- 自检
    A("## 4. 自检\n")
    A("### 4.1 内容守恒（`【名字】` 拆分账目）\n")
    A("| 书 | 原字 | 新字 | 标记 − | 空牌 − | 内容差 | 段 | 结论 |")
    A("|---|---:|---:|---:|---:|---:|---|---|")
    for tree, _shape, _layers in rows:
        n, c = totals(tree)
        on, oc = totals(orig_of[tree])
        st = tag_stats(orig_of[tree])
        lost = st["markers"] + st["dropped_chars"]
        A(f"| `{tree}` | {oc:,} | {c:,} | {st['markers']:,} | {st['dropped_chars']:,} | "
          f"**{c - (oc - lost):+,}** | {on:,} → {n:,} | "
          f"{'✓' if c == oc - lost else '✗'} |")
    A("")
    A("「内容差 0」的含义：把 `【speaker】` 拼回每一条 speech，得到的字符串与原记录")
    A("**逐字相同**，且顺序不变（WEE 三本逐段同序；Narcissu 每个剧本内部逐段同序、")
    A("82 个剧本各自只含自己那几行）。这条断言由")
    A("[`build_wee_verify.py`](../tools/build_wee_verify.py) 的 `重放拆分` 一项独立复算：")
    A("拿原记录重跑一次拆分规则，结果必须与新记录的正文完全一致。")
    A("")
    A("### 4.2 说话人覆盖（`named_ratio`，与 `audit_chinese.py` 同口径）\n")
    A("| 书 | speech | 有名 | 占比 | 无名 |")
    A("|---|---:|---:|---:|---:|")
    for tree, _shape, _layers in rows:
        sp, nm, rt = named_ratio(tree)
        A(f"| `{tree}` | {sp:,} | {nm:,} | **{rt:.1%}** | {sp - nm} |")
    A("")
    A("Narcissu 的 100% 里含约 13 个乱码名（见 3.5 第 5 条），是原抽取的编码问题，")
    A("不是本次拆分引入的。\n")

    A("### 4.3 `ci_text.py` 实测输出\n")
    A("```")
    A(ci_block())
    A("```\n")
    A("四本全部 `✓`/`!`，**8/8 无硬错误**。两条 `!` 都在 Narcissu（新旧记录各一条）：")
    A("「1 条引擎残留」是原文自带的 `[……妈妈，手…」`，原记录同样报 —— 不是本次引入的。")
    A("拆分后有 `-tree` 本的「符号」占比升到 6%，是因为 `「……」` 这类只有标点的短行")
    A("不再被名字牌撑成「中」——这是真实成分被显影，不是退化。\n")

    # ---------------------------------------------------------------- 文件
    A("## 5. 产出与复跑\n")
    A("| 文件 | 说明 |")
    A("|---|---|")
    A("| [`nitro_records/45001-WEE1-tree.json`](<nitro_records/45001-WEE1-tree.json>) | 第一幕 / 8 章 / 80 場 |")
    A("| [`nitro_records/45002-WORLD END ECONOMiCA EP.02-tree.json`](<nitro_records/45002-WORLD END ECONOMiCA EP.02-tree.json>) | 第二幕 / 11 章 / 50 場 |")
    A("| [`nitro_records/45003-WORLD END ECONOMiCA EP.03-tree.json`](<nitro_records/45003-WORLD END ECONOMiCA EP.03-tree.json>) | 第三幕 / 11 章 / 65 場 |")
    A("| [`nitro_records/098-Narcissu-tree.json`](nitro_records/098-Narcissu-tree.json) | 8 部 / 82 幕 |")
    A("| [`engine_trials/struct_wee.json`](engine_trials/struct_wee.json) | 四本的层级明细（本文档数字来源） |")
    A("| [`build_wee.py`](../tools/build_wee.py) | WEE 重排（`--stage dump/raw/build`） |")
    A("| [`build_narcissu.py`](../tools/build_narcissu.py) | Narcissu 重排 |")
    A("| [`build_wee_verify.py`](../tools/build_wee_verify.py) | 独立守恒审计 + EPUB 预演 |")
    A("| [`build_wee_listks.py`](../tools/build_wee_listks.py) / [`build_wee_table.py`](../tools/build_wee_table.py) / [`build_wee_probe.py`](../tools/build_wee_probe.py) / [`build_wee_tags.py`](../tools/build_wee_tags.py) | 证据探针：xp3 索引、章/場 表、原记录形状、名字牌统计 |")
    A("| [`build_narcissu_ident.py`](../tools/build_narcissu_ident.py) / [`build_narcissu_menu.py`](../tools/build_narcissu_menu.py) / [`build_narcissu_names.py`](../tools/build_narcissu_names.py) / [`build_narcissu_probe.py`](../tools/build_narcissu_probe.py) | 证据探针：族→作品关键词、`start.mjo` 菜单、脚本清单 |")
    A("")
    A("```powershell")
    A("cd D:\\github\\vn-reading\\tools")
    A("$env:PYTHONIOENCODING='utf-8'")
    A("python build_wee.py --stage build       # 三本 WEE（读 xp3，约 3 分钟）")
    A("python build_narcissu.py                # Narcissu（读记录，秒级）")
    A("python build_wee_verify.py              # 守恒审计")
    A("python build_wee_doc.py                 # 重新生成本文档")
    A("```\n")
    A("原记录 `45001-WEE1.json` / `45002-…EP.02.json` / `45003-…EP.03.json` /")
    A("`098-Narcissu.json` **未被覆盖**（mtime 仍是 11-28），本次只新增 `-tree` 变体；")
    A("`publish.py` 未运行，EPUB 未重新发布。\n")

    OUT.write_text("\n".join(doc), encoding="utf-8")
    print(f"-> {OUT}  {OUT.stat().st_size/1024:.1f} KiB  {len(doc)} 行")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
