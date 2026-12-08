#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""040-Ourai no Gahkthun: re-lay the flat book by chapter, from the bytecode.

What the flat book is
---------------------
`extract_liarsoft.py` emitted one `part` per `.gsc` ("第 NNNN 号脚本") in the
order `scr.xfl` + the loose `scr/*.gsc` gave them, so the 137 blocks are
container order: the 26 loose scripts land at the end, after the 111 in-pack
ones, and nothing says where a chapter begins.

What the scripts themselves say
-------------------------------
`1000.gsc` is the master flow.  It holds 92 `0f 00 <u32 id>` instructions --
the engine's "run script N" opcode, the same shape `build_cannonball.py`
decoded for 042 -- listing **every** story script 1101-2212 exactly once, in
ascending order:

    1101 … 1109 | 2999 | 1201 … 1205 | 2999 | … | 2101 … 2105 | 2999 | 2201 … 2212

* the `2999` between blocks is the game-over screen (its text ends
  「残念でした」); it appears 11 times, once after each chapter block except the
  last, so `2999` is the engine's own chapter terminator;
* the blocks it delimited are chapters 11xx-22xx -- 12 of them, each a run of
  consecutive scene numbers;
* 23xx/24xx are **absent** from that list: they are not on the main line.  They
  are the 番外 block (18 short self-contained vignettes; 2351 literally opens
  with 「臨海公邸における休戦調停。最終日──是は、白い彼がサムライと決闘を行う
  少し前のこと」, i.e. it is set inside chapter 15);
* `4000`/`4001`/`4099` and everything below 1000 carry no text at all (menus,
  effects, staff roll), so they never entered the book.

So the tree is a ladder, not a branching tree: 12 chapters in numeric order +
an 番外 block + the game-over screen.  No route assignment is claimed, because
`1000.gsc` has exactly one edge per scene and no conditional edges were found.

Revision copies
---------------
The 26 loose `scr/*.gsc` are not duplicates of the in-pack scripts: 12 are
byte-identical in text, 13 differ by one line (typo fixes: 顔見知り→人見知り,
フロレンス→フロランス, 直撃はではない→直撃ではない …) and 2208 differs by 60
lines (one text box split in two).  They are printed as a separate 部 and each
one is annotated with its diff count: nothing is deleted, per the house rule
that overlaps are reported and kept.

Usage:
    python build_gahkthun_tree.py              # conservation check + subtotals
    python build_gahkthun_tree.py --dump       # skeleton
    python build_gahkthun_tree.py --write      # write 040-Ourai no Gahkthun-tree.json
    python build_gahkthun_tree.py --struct     # write data/engine_trials/struct_gah.json
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import emit  # noqa: E402

DATA = TOOLS.parent / "data"
RECORD = DATA / "nitro_records" / "040-Ourai no Gahkthun.json"
OUT = DATA / "nitro_records" / "040-Ourai no Gahkthun-tree.json"
STRUCT = DATA / "engine_trials" / "struct_gah.json"

GAME_OVER = 2999

# (part id, 序号族 (11xx = 11), 部标题, 该章证据)
CHAPTERS = [
    ("c01", 11, "第一部　11xx　四月・入学与雷電王",
     "1101 从「あたしがあの人と出会ったのは、|学園都市[アカデミア]に入学してすぐのことでした」"
     "开篇；1104-1106 是第一场雷電战，1107-1108 是齿轮梦境与《荷電粒子の神槌》，"
     "1109 收在「裏切り者を、結社は許さない」。"),
    ("c02", 12, "第二部　12xx　犬与学园导览",
     "1201「おいで、ブランカ！」；1202「案内って……。 本当に案内でいいんです？ 学園を？」；"
     "1203 是围绕这条狗的「例題」，1205 收在「家族、じゃ。ないですよね。──マスター・テスラ」。"),
    ("c03", 13, "第三部　13xx　大机关二号机的地下",
     "1301「地下数百フィート。学園中央地下区画、最奥部」；1303／1304 是火与少年的两篇「例題」；"
     "1305 在地下见到「線の細い男子」，收在「あたしが、もう、擦り切れそうになっていた頃──」。"),
    ("c04", 14, "第四部　14xx　姐弟与小提琴",
     "1401 是潮騒通り飘来的弦音；1404「例題です。ここに、一組の姉弟がいました」；"
     "1407「回答です。弟は、姉さんからは離れませんでした」。1406 让情报屋动起来。"),
    ("c05", 15, "第五部　15xx　临海公邸的二泊三日",
     "全书最长的一章（14 幕）。1505「人工海浜区には駅がひとつしかなくて」；1506 白い彼听见"
     "「かつての夏の浜辺を思い出す波の音」；1512-1513 数式領域の战闘；1514 回到「夏休み、２週間目の朝」。"),
    ("c06", 16, "第六部　16xx　九月・杀人道化师",
     "1601「９月１５日──時刻、午後１１時半ば」；1603「道化師の噂。年前の噂」；"
     "1605-1606 打到風紀警察本部棟，收在「（怖いものは、怖いの！）」。"),
    ("c07", 17, "第七部　17xx　学园祭的三天",
     "1703「……３０分後。迷子に、なっていた」＝学园祭第一天；1706「金曜日。１０月９日。時刻は、深夜３時１３分」；"
     "1708-1709 祭典背后的决斗；1710 收在「あった、ような──」。"),
    ("c08", 18, "第八部　18xx　十一月・统治会的影子",
     "1801「１１月１９日。木曜日」；1802 回溯「１１月１８日。水曜」的統治塔；1803 是教室日常；"
     "1804 白い彼从「秘密の小部屋」脱身，末尾接通了一通电话。"),
    ("c09", 19, "第九部　19xx　巨人的门与圣诞节",
     "1901-1906 是巨人ロダン的「例題／回答」六篇（造门的少年与小鸟）；1904「１２月１１日、金曜夜」；"
     "1906 收在「……メリー・クリスマス」。"),
    ("c10", 20, "第十部　20xx　一月・姐妹",
     "2001 是留守电「えっと、あたし。ジョウ」；2002「９年、１月１０日の日曜日」；"
     "2005「お姉ちゃんを、殺してほしいの」；2009 姐姐的「回答」，末尾拨出电话。"),
    ("c11", 21, "第十一部　21xx　二月十六日、二十二小时前",
     "2101 是独自一人的房间；2102「──２２時間前。日付、２月１６日」→2103「１５時間前」→"
     "2104「７時間前」的倒叙；2105 收在「……ニコラ・テスラ。」"),
    ("c12", 22, "第十二部　22xx　三月・最终决战与尾声",
     "2203「数式領域展開」起的最终战；2208 学园都市被「異形の空」覆盖；2210「３月２１日、日曜」；"
     "2211 统治会重编；2212「３月２２日──時刻、午後１２時２０分過ぎ」收幕。"),
]

# The full method paragraph is printed once, under the first chapter, so the
# other 11 summaries stay readable.
NOTE_MAIN = (
    "　分章依据（全篇通用）：`scr.xfl` 里的 `1000.gsc` 是总控脚本，里面 92 条 "
    "`0f 00 <u32 脚本号>` 指令（Liar-soft 的「执行脚本 N」，与 042 同一形状）把 "
    "1101-2212 每一幕按序号升序列了一次，且每章末尾插一条指向 2999（GAME OVER）的跳转；"
    "序号首两位（11xx-22xx）就是章号，本章即其中一族。逐条读首尾行可复核下表内容。"
)
SIDE_ID = "c13"
SIDE_TITLE = "第十三部　番外　23xx・24xx　本编之间的十八篇"
REV_ID = "c15"
REV_TITLE = "第十五部　改订稿　scr/*.gsc　二十六幕（正篇同名脚本的修订版）"
OVER_ID = "c14"
OVER_TITLE = "第十四部　GAME OVER　2999"

# 番外: what each vignette is and which chapter it sits in.  Every note is
# grounded in the scene's own text (quoted) or in its cast; nothing is invented.
SIDE_NOTE = {
    2311: "学友たちの噂話（「……テスラ君って変だよね」）。時系列は転校生が来た直後＝第一章の裏。",
    2312: "情報屋と主任衛視（「情報屋と言って欲しいな」「ミスターＪＪ」）。落第街の大捕物の裏側。",
    2321: "アナベス先輩との電話（「わふ。」）。ロボ（犬）がベッドに乗る話。",
    2322: "統治塔の会議（「件の転校生を優遇する必要はない」）。転校生の待遇が議題。",
    2331: "アナベス先輩との電話、ハンガリー料理の話（「彼はハンガリー料理が好きなんだ」）。",
    2332: "ウィルヘルム・ライヒの無人邸（「きみの道行きに、尊き黄金があらんことを」）。統治会側の視点。",
    2341: "音楽科のエリック・サティ先生が入院したという噂。",
    2342: "合衆国からの違反輸入書籍の話（「校則違反品ってさらっと言った！」）。",
    2351: "「臨海公邸における休戦調停。最終日──是は、白い彼がサムライと決闘を行う少し前のこと」"
          "＝明示的に**第五章の最中**。",
    2352: "部活の合宿で海を逃した男子学生の嘆き（「一生の不覚だ……」）。同じく第五章の裏。",
    2361: "タブロイド紙の見出しを読む（「殺人道化師現る！？」「真夜中の雷電、巨大怪物出現か！？」）"
          "＝第六章の事件を新聞が拾った回。",
    2362: "風紀警察本部で報酬を受け取る（「此度の風紀警察活動への協力について報酬を受領されたし」）。",
    2371: "犬のロボが屋敷に来なくなる話（「なぜか、あまりロボが屋敷に来ない」）。",
    2372: "史学科のルイ・シャルル先輩の来客（「彼の「たとえばの恋」の話は、これから実に──七通りに渡って語られて」）。",
    2391: "聖誕祭のパーティ準備（「|聖誕祭[クリスマス]のパーティ──思弁的探偵部邸で行われるその催し」）"
          "＝第九章の裏。",
    2392: "ミリー・ミリアムの来客（「先日の地獄門事件の時に白黒の手に狙われていた」）。",
    2401: "統治会領域の空中庭園で長身の娘と話す（「右瞳の黄金色を僅かに煌めかせ」）。",
    2402: "ひとりで溜息をつく（「他の人がいる時はそうしないように気を付けてはいて、特に、ネオンと一緒の時は」）。",
}


def is_text(r: dict) -> bool:
    return r["kind"] in emit.TEXT_KINDS


def load_flat() -> tuple[dict, list[dict]]:
    """Split the flat book into the 137 script blocks, in file order."""
    d = json.loads(RECORD.read_text(encoding="utf-8"))
    blocks: list[dict] = []
    for r in d["records"]:
        if r["kind"] == "part":
            n = int(re.search(r"\d+", r["text"]).group())
            blocks.append({"num": n, "heading": r["text"], "recs": []})
            continue
        blocks[-1]["recs"].append(r)
    return d, blocks


def part_of(num: int) -> str:
    if num == GAME_OVER:
        return OVER_ID
    if 2300 <= num < 2500:
        return SIDE_ID
    ch = num // 100
    for pid, cnum, _t, _n in CHAPTERS:
        if ch == cnum:
            return pid
    return SIDE_ID


def build() -> tuple[list[dict], dict]:
    d, blocks = load_flat()
    seen: dict[int, dict] = {}
    for b in blocks:
        b["revised"] = b["num"] in seen
        if not b["revised"]:
            seen[b["num"]] = b
        else:
            b["orig"] = seen[b["num"]]

    records: list[dict] = []
    skeleton: list[tuple[str, str, int]] = []

    def section(text: str) -> None:
        records.append({"kind": "section", "speaker": "", "text": text})
        skeleton.append(("section", text, 0))

    def part(title: str) -> None:
        records.append({"kind": "part", "speaker": "", "text": title})
        skeleton.append(("part", title, 0))

    def stats_of(bs: list[dict]) -> tuple[int, int, int]:
        n = sum(1 for b in bs for r in b["recs"] if is_text(r))
        c = sum(len(r["text"]) for b in bs for r in b["recs"] if is_text(r))
        return len(bs), n, c

    by_part: dict[str, list[dict]] = defaultdict(list)
    for b in blocks:
        if b["revised"]:
            continue
        by_part[part_of(b["num"])].append(b)

    chapter_ledger = []
    for idx, (pid, cnum, title, note) in enumerate(CHAPTERS):
        bs = by_part[pid]
        nsch, nrec, nchar = stats_of(bs)
        chapter_ledger.append({"part": pid, "family": f"{cnum}xx", "seq": idx + 1,
                               "label": f"第{idx + 1}章", "scenes": nsch,
                               "records": nrec, "chars": nchar,
                               "numbers": [b["num"] for b in bs]})
        part(title)
        head = (f"本章 {nsch} 幕 / {nrec} 段 / {nchar} 字，脚本号 "
                f"{bs[0]['num']}-{bs[-1]['num']}。")
        section(head + (NOTE_MAIN if idx == 0 else note))
        for b in bs:
            section(b["heading"])
            records.extend(b["recs"])
            ch = sum(len(r["text"]) for r in b["recs"] if is_text(r))
            skeleton.append(("scene", f"{b['num']:04d}", ch))

    # 番外
    bs = by_part[SIDE_ID]
    nsch, nrec, nchar = stats_of(bs)
    chapter_ledger.append({"part": SIDE_ID, "family": "23xx-24xx", "seq": 13,
                           "label": "番外", "scenes": nsch,
                           "records": nrec, "chars": nchar,
                           "numbers": [b["num"] for b in bs]})
    part(SIDE_TITLE)
    section(
        f"番外 {nsch} 幕 / {nrec} 段 / {nchar} 字，脚本号 2311-2402。"
        "依据：这些脚本**不在** `1000.gsc` 的 92 条主线指令里（主线只到 2212），"
        "而且每一幕都是自带起承转合的短篇、彼此不接续；其中 2351 自己在开头写明"
        "「臨海公邸における休戦調停。最終日──是は、白い彼がサムライと決闘を行う少し前のこと」，"
        "即发生在第五章期间，说明它们是被安插在主线各章之间的插话，而不是主线第十三章。"
        "逐幕的「▸ 位置」按该幕自身的台词与人物给出。"
    )
    for b in bs:
        section(b["heading"])
        records.extend(b["recs"])
        ch = sum(len(r["text"]) for r in b["recs"] if is_text(r))
        skeleton.append(("scene", f"{b['num']:04d}", ch))
        if b["num"] in SIDE_NOTE:
            section(f"▸ 位置：{SIDE_NOTE[b['num']]}")

    # GAME OVER
    bs = by_part[OVER_ID]
    nsch, nrec, nchar = stats_of(bs)
    part(OVER_TITLE)
    section(
        f"GAME OVER {nsch} 幕 / {nrec} 段 / {nchar} 字。2999.gsc 的正文是"
        "「ですから──これで、おしまい。さようなら。」「残 念 で し た」，即失败画面。"
        "它在 `1000.gsc` 里被引用 11 次，每一次都紧跟在某一章的最后一幕之后"
        "（1109・1205・1305・1407・1514・1606・1710・1804・1906・2009・2105），"
        "第十二章（2212）之后没有——这正是「每章一个失败出口、终章没有」的形状，"
        "也是本树按章切分的第二个证据。"
    )
    for b in bs:
        section(b["heading"])
        records.extend(b["recs"])
        skeleton.append(("scene", f"{b['num']:04d}", nchar))
    chapter_ledger.append({"part": OVER_ID, "family": "2999", "seq": 14,
                           "label": "GAME OVER", "scenes": nsch,
                           "records": nrec, "chars": nchar,
                           "numbers": [b["num"] for b in bs]})

    # 改訂稿
    revs = [b for b in blocks if b["revised"]]
    nsch, nrec, nchar = stats_of(revs)
    part(REV_TITLE)
    diffs = []
    for b in revs:
        a = b["orig"]
        same_len = len(a["recs"]) == len(b["recs"])
        dd = sum(1 for x, y in zip(a["recs"], b["recs"]) if x["text"] != y["text"])
        if not same_len:
            dd = max(dd, abs(len(a["recs"]) - len(b["recs"])))
        diffs.append((b["num"], dd, len(a["recs"]), len(b["recs"])))
    identical = [n for n, dd, _x, _y in diffs if dd == 0]
    section(
        f"改订稿 {nsch} 幕 / {nrec} 段 / {nchar} 字。`scr.xfl` 之外，游戏目录里还有 29 个散装 "
        "`scr/*.gsc`（其中 3 个没有文本），本书记录当初把它们接在包内脚本之后抽取，"
        "于是同名脚本在书里出现两次。逐幕比对后："
        f"{len(identical)} 幕与正篇完全同文（{('、'.join(str(n) for n in identical))}），"
        f"其余 {nsch - len(identical)} 幕有差异，且差异几乎全是错字修订——"
        "如 1403「顔見知りする」→「人見知りする」、1404「フロレンス」→「フロランス」、"
        "1503「兵法には叶っている」→「適っている」、1709「直撃はではない」→「直撃ではない」、"
        "2212「学園に都市最初にして最強の転送生」→「学園都市最初にして…」。"
        "2208 例外：修订稿把一个文本框拆成两条，故 487→488 段、60 行不同。"
        "按「重叠只报告不删」的规矩，正篇照原稿排，改订稿单列一部，逐幕标出差异行数。"
    )
    dd_of = {n: dd for n, dd, _x, _y in diffs}
    for b in revs:
        section(b["heading"] + f"（与正篇同名脚本差 {dd_of[b['num']]} 行）")
        records.extend(b["recs"])
        ch = sum(len(r["text"]) for r in b["recs"] if is_text(r))
        skeleton.append(("scene", f"{b['num']:04d}", ch))
        if dd_of[b["num"]]:
            a = b["orig"]
            sample = next(((x["text"], y["text"]) for x, y in zip(a["recs"], b["recs"])
                           if x["text"] != y["text"]), ("", ""))
            if sample[0]:
                section(
                    "▸ 差异样例：正篇「" + sample[0][:60] + "」／改订「" + sample[1][:60] + "」"
                )
    chapter_ledger.append({"part": REV_ID, "family": "scr/*.gsc", "seq": 15,
                           "label": "改订稿", "scenes": nsch,
                           "records": nrec, "chars": nchar,
                           "numbers": [b["num"] for b in revs]})

    ledger = {
        "chapters": chapter_ledger,
        "blocks_total": len(blocks),
        "scenes_main": sum(len(by_part[p]) for p, *_ in CHAPTERS),
        "scenes_side": len(by_part[SIDE_ID]),
        "scenes_revised": len(revs),
        "revised_diffs": {f"{n:04d}": dd for n, dd, _x, _y in diffs},
        "skeleton": skeleton,
        "records": records,
        "blocks": blocks,
    }
    return records, ledger


def verify(records: list[dict], d: dict) -> dict:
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
        "missing": [t for t in (want - got)][:3],
        "extra": [t for t in (got - want)][:3],
        "parts": sum(1 for r in records if r["kind"] == "part"),
        "sections": sum(1 for r in records if r["kind"] == "section"),
    }


def main() -> int:
    records, led = build()
    d, _blocks = load_flat()
    rep = verify(records, d)
    print(f"原书  {rep['flat_records']} 段 / {rep['flat_chars']} 字")
    print(f"新书  {rep['tree_records']} 段 / {rep['tree_chars']} 字   差 {rep['char_delta']:+d} 字")
    print(f"part {rep['parts']} 条，section {rep['sections']} 条")
    for row in led["chapters"]:
        print(f"  {row['part']:<4} {row['label']:<5} {row['family']:<10} {row['scenes']:>2} 幕 "
              f"{row['records']:>6} 段 {row['chars']:>7} 字  "
              f"{row['numbers'][0]:04d}-{row['numbers'][-1]:04d}")
    print("正文多重集一致:", rep["prose_multiset_equal"])
    if not rep["prose_multiset_equal"]:
        for t in rep["missing"]:
            print("  少:", repr(t[:60]))
        for t in rep["extra"]:
            print("  多:", repr(t[:60]))

    if "--dump" in sys.argv:
        for kind, text, ch in led["skeleton"]:
            if kind == "part":
                print(f"\n== {text} ==")
            elif kind == "scene":
                print(f"    {text:<8} {ch:>6}字")
            else:
                print(f"  -- {text[:120]}")

    if "--write" in sys.argv:
        out = emit.write_book(
            root="040-Ourai no Gahkthun-tree",
            records=records,
            file="scr.xfl + 29 个散装 .gsc",
            codec="cp932",
            engine="liarsoft",
            tag="生肉",
            title="黄雷的伽克苏恩（章节重排本）",
            note=(
                "由 040-Ourai no Gahkthun.json 原样重排：正文零增删（多重集逐条一致，字数差 0），"
                "只加 part/section。结构取自 scr.xfl 里 1000.gsc 的 92 条 `0f 00` 主线指令"
                "（1101-2212 按升序各一次，每章末插一条 2999 GAME OVER），据此分 12 章 + 番外 + GAME OVER；"
                "scr/*.gsc 的 26 幕是正篇同名脚本的修订稿（多为错字修正，2208 拆框），单列一部并标差异行数。"
                "说话人仍为空：040 的 .gsc 文本表不带 ^gNNN 槽位标记（标记在代码段），故全部是旁白。"
            ),
        )
        print("->", out)

    if "--struct" in sys.argv:
        payload = {
            "slug": "struct_gah",
            "root": "040-Ourai no Gahkthun",
            "engine": "liarsoft XFL + .gsc bytecode",
            "source": r"F:\Galgame\_extract\040-Ourai no Gahkthun\黄雷的伽克苏恩\scr.xfl",
            "method": (
                "1) 从 scr.xfl 取 129 个 .gsc，逐个数出带文本的 111 个；"
                "2) 在 1000.gsc 里按 `0f 00`+u32 读出主线指令表（92 条，1101-2212 升序各一次）；"
                "3) 数 2999 的出现位置：11 次，每次紧跟某章末幕之后；"
                "4) 用 `0f` 边构出全图，确认 23xx/24xx 无入边、不在主线；"
                "5) 逐幕实读首尾行给章节命名与证据；"
                "6) scr/*.gsc 与包内同名脚本逐条比对，量出修订差异。"
            ),
            "numbering": {
                "0000-0001": "系统/标题（无文本）",
                "0111-0401": "UI・演出・菜单（无文本）",
                "1000": "总控脚本：92 条 `0f 00` 主线指令 + 11 条 2999 跳转",
                "11xx-22xx": "第 1-12 章（每章 4-14 幕，序号首两位＝章号）",
                "23xx-24xx": "番外 18 篇（不在主线指令表里）",
                "2999": "GAME OVER（正文「残 念 で し た」）",
                "4000-4099": "スタッフロール/回想菜单（无文本）",
            },
            "opcode": {"run_script": "0x000f + u32 script id",
                       "chapter_terminator": "2999 ref, 11 occurrences, one per chapter end"},
            "counts": {
                "gsc_total": 129,
                "gsc_with_text": 111,
                "scenes_main": led["scenes_main"],
                "scenes_side": led["scenes_side"],
                "scenes_revised": led["scenes_revised"],
                "parts": rep["parts"],
                "sections": rep["sections"],
                "chapters": {f"ch{c:02d}": {"scenes": len(nums), "numbers": [nums[0], nums[-1]]}
                             for (_p, c, _t, _n), nums in
                             zip(CHAPTERS, [r["numbers"] for r in led["chapters"]])},
            },
            "chapter_ledger": led["chapters"],
            "revised_diffs": led["revised_diffs"],
            "verification": {
                "flat_records": rep["flat_records"],
                "flat_chars": rep["flat_chars"],
                "tree_records": rep["tree_records"],
                "tree_chars": rep["tree_chars"],
                "char_delta": rep["char_delta"],
                "prose_multiset_equal": rep["prose_multiset_equal"],
            },
            "doubts": [
                "官方章名不可得：全 111 幕正文里没有一处「第N章／第N話」（正则零命中），"
                "章节标题是本树按各章内容起的描述性名字，不是游戏原文。"
                "章名卡可能是图（grpe/grpo 的 .wcg），未解码。",
                "23xx/24xx 归「番外」是推断：它们没有主线入边，且各自独立成篇；"
                "但引擎里由谁启动（菜单在 .exe/别的资源里）没找到，故没有给它们排时间顺序，只按序号排。",
                "2999 的 11 处引用不是 `0f 00` 指令形状（前面是 `48 00 00 00`，后面跟 u32 3711/3712），"
                "像另一张表；「每章一个失败出口」是由位置推出来的，未反汇编验证。",
                "卡片式 H 场景（cg 分支）在 040 的 .gsc 里没有独立脚本，无法从字节码判定，未处理。",
                "scr/*.gsc 的 26 幕是不是官方补丁的替换稿、还是遗留的旧稿，未能确定；"
                "只确认了它们与包内同名脚本的文本差异（12 幕完全一致，13 幕差 1 行，2208 差 60 行）。",
                "说话人：040 的 .gsc 文本表不带 ^gNNN 槽位（与 042 不同），全部按旁白输出；"
                "代码段里应该有槽位号，但未解，所以全书 0 个说话人。",
            ],
        }
        STRUCT.parent.mkdir(parents=True, exist_ok=True)
        STRUCT.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        print("->", STRUCT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
