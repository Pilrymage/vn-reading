#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""060-Kagetsu Tohya（月姫 歌月十夜）为平铺记录重排结构，正文一字不动。

原书是怎么来的
--------------
`rebuild_nscripter.py` 调 `engine_nscripter.read()` 线性走 `nscript.dat`：
`*label` 被丢弃，`sNNN`（场面正文）与 `fNNN`（选择/分流块）的层次全被拍平，
而且因为脚本文件里「正文层」在前、「流程层」在后，**333 条选项全部堆在书末**。

本文件依据的结构证据（全部来自脚本自身，未外部臆造）
----------------------------------------------------
1. 脚本里保留着原始分文件头，共 11 段：

       ;　 title　 : 月姫 お祭りディスク フロー : 平日．学校その２
       ;	file	: 1002.txt

   1000 タイトル．ギャラリー．オプション / 1001 平日学校その１ / 1002 平日．学校その２ /
   1003 平日．学校その３ / 1004 文化祭．体育祭ルート / 1005 平日．屋敷その１ /
   1006 平日．屋敷その２ / 1007 放課後．外 / 1008 休日その１ / 1100 サブルーチン /
   1010 op,ep,夏祭り,夢十夜など。
2. `*fNNN` 一律 `gosub *sNNN`（282 个 f 块、266 个 s 块），所以每个场面的
   「原始文件」＝ 它的 f 双胞胎在流程层里的位置。`*seNNN` 全是 `return` 空块（0 段）。
3. 番外与附加模式由作品自己的标题菜单 `*gamestart_menu` 分支：
   `*yume`（夢十夜）/ `*summer`（夏の名残）/ `*twilight`（黄昏）/ `*ciel_teacher`（知得留先生講座）/
   `*gallery` / `*imagemode`；`*yoiyumetsuki`（宵夢月）是第 5 张 ED 图 ed_n01e 的终幕。

产出
----
* `data/nitro_records/060-Kagetsu Tohya-tree.json`
* `data/engine_trials/struct_rest.json` 的 kagetsu 段（与另两部合并写，见 --struct）

用法：`python build_kagetsu_tree.py`（守恒检查）`--dump`（打印骨架）`--write`（落盘）
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import build_kagetsu_probe as P  # noqa: E402
import emit  # noqa: E402
import engine_nscripter as NS  # noqa: E402

DATA = TOOLS.parent / "data"
RECORD = DATA / "nitro_records" / "060-Kagetsu Tohya.json"
SCRIPT = Path(r"F:\Galgame\_extract\060-Kagetsu Tohya\月姬 歌月十夜\nscript.dat")

# ---- 原始文件头（行号 → 文件名），由脚本正文实测 --------------------------------
HEADERS = [
    (57931, "1000", "タイトル．ギャラリー．オプション"),
    (58850, "1001", "平日学校その１"),
    (59074, "1002", "平日．学校その２"),
    (59313, "1003", "平日．学校その３"),
    (59713, "1004", "文化祭．体育祭ルート"),
    (59912, "1005", "平日．屋敷その１"),
    (60387, "1006", "平日．屋敷その２"),
    (60519, "1007", "放課後．外"),
    (60742, "1008", "休日その１"),
    (61062, "1100", "サブルーチン"),
    (62849, "1010", "op,ep,夏祭り,夢十夜など"),
]

PARTS = [
    ("prologue", "第一部　序章　四月一日の朝"),
    ("school", "第二部　平日　学校（1001〜1003）"),
    ("festival", "第三部　文化祭・体育祭（1004）"),
    ("house", "第四部　平日　屋敷（1005〜1006）"),
    ("after", "第五部　放課後・外（1007）"),
    ("holiday", "第六部　休日（1008）"),
    ("final", "第七部　終盤　十夜への扉（1001 の分岐門）"),
    ("yume", "第八部　夢十夜（第一夜〜第十夜）"),
    ("yoiyume", "第九部　宵夢月（終幕）"),
    ("extra", "第十部　番外編　黄昏・夏の名残・知得留先生講座"),
    ("mode", "第十一部　追加モード　琥珀のクイズ・画廊"),
    ("system", "第十二部　系统与错误讯息"),
]

# 具名流程块 → 它 gosub 的场面（这些块的选项/文字紧接该场面之后排放）
TWIN = {
    "twilight_op": "s520", "twilight_op_2": "s521", "twilight_op_3": "s522", "twilight_ep": "s523",
    "ciel_teacher_1": "s524", "ciel_teacher_2": "s525", "ciel_teacher_3": "s526",
    "ciel_teacher_4": "s527", "ciel_teacher_5": "s547",
    "yume01": "s528", "yume02": "s529", "yume03": "s530", "yume04": "s531", "yume05": "s532",
    "yume06": "s533", "yume07": "s534", "yume08": "s535", "yume09": "s536", "yume10": "s537",
    "yoiyumetsuki": "s543",
    "summer_ark": "s538", "summer_ciel": "s539", "summer_akiha": "s540",
    "summer_hisui": "s541", "summer_kohaku": "s542",
}


def spans_map(text: str):
    return {n: (a, b) for n, a, b in P.label_spans(text)}


def phase_of_number() -> dict[int, str]:
    """`fNNN` 所在原始文件 → 该号码的归属文件（据此定部）。"""
    text = NS.trim_leading_system(NS.decode_nsc(SCRIPT.read_bytes()))
    spans = P.label_spans(text)
    lo, off = [], 0
    for line in text.splitlines(True):
        lo.append(off)
        off += len(line)

    def region(pos: int) -> str:
        name = ""
        for lineno, code, _title in HEADERS:
            if lo[lineno] <= pos:
                name = code
        return name

    out: dict[int, str] = {}
    for n, a, _b in spans:
        m = re.match(r"^f(\d+)$", n)
        if m:
            out[int(m.group(1))] = region(a)
    return out


def call_graph(text: str) -> dict[str, list[str]]:
    spans = P.label_spans(text)
    callers: dict[str, list[str]] = defaultdict(list)
    for n, a, b in spans:
        for target in re.findall(r"(?:gosub|goto|selgosub|jumpf)\s+[^\n]*?\*([A-Za-z0-9_]+)", text[a:b]):
            callers[target].append(n)
    return callers


def scene_titles(units: dict[str, list[dict]]) -> dict[str, str]:
    """从「该场景「…」已经显示。」这句原文里取出作品自己的场面名。"""
    pat = re.compile(r"该场景「(.+?)」已(?:经)?显示")
    out = {}
    for key, recs in units.items():
        for rec in recs[:6]:
            m = pat.search(rec["text"])
            if m:
                out[key] = m.group(1)
                break
    return out


def block_part(key: str, num: dict[int, str]) -> str:
    if key in TWIN:
        key = TWIN[key]
    if key in ("loaded", "s1"):
        return "prologue"
    if re.match(r"^quiz", key):
        return "mode"
    if key in ("start", "skid", "endofplay") or key.startswith("imagemode"):
        return "system"
    if re.match(r"^s\d+$", key):
        n = int(key[1:])
        if n in (403, 404, 405, 519):
            return "final"
        if 528 <= n <= 537 or n in (544, 545, 546):
            return "yume"
        if n == 543:
            return "yoiyume"
        if 520 <= n <= 523 or 524 <= n <= 527 or 538 <= n <= 542 or 547 <= n <= 556:
            return "extra"
        code = num.get(n, "")
        return {
            "1001": "school", "1002": "school", "1003": "school",
            "1004": "festival", "1005": "house", "1006": "house",
            "1007": "after", "1008": "holiday",
        }.get(code, "school")
    raise SystemExit(f"unassigned block: {key}")


def build() -> tuple[list[dict], dict]:
    text = NS.trim_leading_system(NS.decode_nsc(SCRIPT.read_bytes()))
    spans = P.label_spans(text)
    sp = spans_map(text)
    text_of = {n: text[a:b] for n, a, b in spans}

    # ---- 逐条 (label, record)，与平铺本逐条对齐 -------------------------------
    pairs: list[tuple[str, dict]] = []
    for lab, rec in P.parse_labelled(text):
        t = rec.get("text") or ""
        if t.startswith("["):
            m = NS.INLINE_SPEAKER.match(t)
            if m:
                rest = (m.group(3) or "").strip("\u3000 ")
                if not rest:
                    continue
                kind = "speech" if rest.startswith(("「", "『", "（", "(")) else rec.get("kind", "text")
                pairs.append((lab, {**rec, "kind": kind, "speaker": m.group(1).strip(), "text": rest}))
                continue
        pairs.append((lab, rec))
    pairs = [(l, r) for l, r in pairs if r["kind"] in ("text", "choice")]

    book, meta = P.load_book()
    if [r for _l, r in pairs] != book:
        raise SystemExit("平铺本与脚本重放不一致，先查 parse 差异")

    units: dict[str, list[dict]] = defaultdict(list)
    for lab, rec in pairs:
        units[lab].append(rec)

    # ---- 分歧点：每个 fNNN 的选项 → 落点 -------------------------------------
    choice_blocks = {k: v for k, v in units.items() if k.startswith("f")}
    forks: dict[str, list[tuple[str, str]]] = {}
    for key, body in text_of.items():
        if not key.startswith("f"):
            continue
        opts = [o for o in NS.parse_choices(body) if o]
        targets = re.findall(r"\*([A-Za-z0-9_]+)", body.split("select", 1)[-1] if "select" in body else "")
        targets = [t for t in targets if t != key]
        if opts:
            forks[key] = list(zip(opts, targets))

    num = phase_of_number()
    titles = scene_titles(units)
    callers = call_graph(text)

    # 幕 = 号码 sNNN + 其 fNNN（选项）
    scenes: dict[str, list[dict]] = {}
    scene_part: dict[str, str] = {}
    order_hint: dict[str, int] = {}
    for key, recs in units.items():
        if key.startswith("f") or key in TWIN:
            continue
        scenes[key] = recs
        scene_part[key] = block_part(key, num)
        m = re.match(r"^s(\d+)$", key)
        order_hint[key] = int(m.group(1)) if m else (0 if key == "loaded" else 10 ** 6)

    stats = {
        "units": len(units),
        "scenes": len(scenes),
        "f_blocks": len(choice_blocks),
        "choice_records": sum(1 for _l, r in pairs if r["kind"] == "choice"),
        "forks": len(forks),
        "phase_map": {str(k): v for k, v in sorted(num.items())},
        "titles": titles,
        "callers": {k: sorted(set(v)) for k, v in callers.items() if k.startswith(("s5", "yume", "summer", "twilight", "ciel"))},
    }

    records: list[dict] = []
    skeleton: list[tuple[str, str, int]] = []

    def section(t: str) -> None:
        records.append({"kind": "section", "speaker": "", "text": t})
        skeleton.append(("section", t, 0))

    def part(pid: str, title: str) -> None:
        records.append({"kind": "part", "speaker": "", "text": title})
        skeleton.append(("part", title, 0))

    def emit_scene(key: str) -> None:
        recs = scenes[key]
        records.extend(recs)
        skeleton.append(("scene", key, sum(len(r["text"]) for r in recs)))
        # 具名流程块（yume07 / twilight_op / ciel_teacher_N …）紧跟它的场面
        for lab, tgt in TWIN.items():
            if tgt != key or lab not in units:
                continue
            if lab in forks:
                arms = []
                for i, (opt, t2) in enumerate(forks[lab], 1):
                    mark = "①②③④⑤"[i - 1] if i <= 5 else str(i)
                    arms.append(f"{mark} {opt} → {t2}")
                section(f"▸ 分歧点 {lab}：" + "　".join(arms))
            records.extend(units.pop(lab))
            skeleton.append(("choices", lab, 0))
        fb = "f" + key[1:] if re.match(r"^s\d+$", key) else ""
        if fb in forks:
            arms = []
            for i, (opt, tgt) in enumerate(forks[fb], 1):
                mark = "①②③④⑤"[i - 1] if i <= 5 else str(i)
                arms.append(f"{mark} {opt} → {tgt}")
            section(f"▸ 分歧点 {fb}：" + "　".join(arms))
        if fb in choice_blocks:
            records.extend(choice_blocks.pop(fb))
            skeleton.append(("choices", fb, 0))

    part_map: dict[str, list[str]] = defaultdict(list)
    for key in scenes:
        part_map[scene_part[key]].append(key)

    titles_by_part = dict(PARTS)
    intro = {
        "prologue": "起動直後の挨拶と、四月一日の朝。",
        "school": "平日の学校。1001〜1003 の三つの元ファイルは同じ「学校」段階の分割で、"
                  "番号順に読めばそのまま一日の流れになる。",
        "festival": "1004.txt 文化祭・体育祭ルート。",
        "house": "平日の屋敷（1005〜1006）。帰宅〜翡翠〜秋葉〜夕食〜夜の茶会。",
        "after": "1007.txt 放課後・外（街・公園・アルクェイドの部屋・シエルの部屋）。",
        "holiday": "1008.txt 休日その１。",
        "final": "一日の門 f403／f404／f405 と、猫の呪いの終わる f519。"
                 "f405 は「夢の終わり」で、ここから夢十夜の締めへ入る。",
        "yume": "夢十夜 第一夜〜第十夜。各夜は gosub *s528〜*s537。"
                "第七夜だけ選択（琥珀／翡翠）で s544 と s545 に分かれ、s546 で合流する。",
        "yoiyume": "宵夢月（*yoiyumetsuki → s543）。ED 画像 ed_n01e、スタッフロール付きの終幕。",
        "extra": "番外編。黄昏（*twilight → s520〜s523）、夏の名残 五篇（*summer_* → s538〜s542）、"
                 "知得留先生講座（*ciel_teacher_* → s524〜s527・s547〜s556）。",
        "mode": "追加モード。琥珀のクイズ三本（f135 → *quiz）と画廊（*gallery／*imagemode）。",
        "system": "起動チェック・エラー・ゲーム終了処理。",
    }

    scene_chars: dict[str, int] = {}
    # 有声但无同名场面的流程块（例 f232「你怎么来这里了。」）
    loose: dict[str, list[str]] = defaultdict(list)
    for k in list(choice_blocks):
        pid = block_part("s" + k[1:], num) if re.match(r"^f\d+$", k) else "system"
        loose[pid].append(k)
    for pid, title in PARTS:
        keys = part_map.get(pid, [])
        keys.sort(key=lambda k: (order_hint.get(k, 10 ** 6), k))
        part(pid, title)
        part_start = len(records)
        n_seg = sum(len([r for r in scenes[k]]) for k in keys)
        n_chr = sum(sum(len(r["text"]) for r in scenes[k]) for k in keys)
        section(f"{intro.get(pid, '')}（{len(keys)} 幕 / {n_seg} 段 / {n_chr} 字）".strip())
        for key in keys:
            t = titles.get(key, "")
            head = f"▸ {key}" + (f"　《{t}》" if t else "")
            section(head)
            emit_scene(key)
        for k in loose.get(pid, []):
            if k not in choice_blocks:
                continue
            section(f"▸ 独立した選択ブロック {k}（同名の場面なし）")
            records.extend(choice_blocks.pop(k))
            skeleton.append(("choices", k, 0))
        scene_chars[pid] = sum(
            len(r["text"]) for r in records[part_start:] if r.get("kind") in emit.TEXT_KINDS
        )

    # 残留（理论上为空）：一律追加在最后一部的末尾，绝不丢
    left = {k: v for k, v in choice_blocks.items()}
    for k in left:
        section(f"▸ 未分類ブロック {k}")
        records.extend(left[k])
        skeleton.append(("choices", k, 0))

    stats["skeleton"] = skeleton
    stats["records"] = records
    stats["parts"] = {pid: len(part_map.get(pid, [])) for pid, _t in PARTS}
    stats["chars_by_part"] = scene_chars
    return records, stats


def main() -> int:
    write = "--write" in sys.argv
    dump = "--dump" in sys.argv
    records, stats = build()
    body = [r for r in records if r.get("kind") in emit.TEXT_KINDS]
    st = emit.stats(body)
    flat = json.loads(RECORD.read_text(encoding="utf-8"))
    print(f"原书  {flat['stats']['records']} 段 / {flat['stats']['chars']} 字")
    print(f"新书  {st['records']} 段 / {st['chars']} 字   差 {st['chars'] - flat['stats']['chars']:+d} 字")
    print(f"part {sum(1 for r in records if r['kind'] == 'part')} 条，"
          f"section {sum(1 for r in records if r['kind'] == 'section')} 条")
    print("按部幕数:", stats["parts"])
    print("按部字数:", stats["chars_by_part"])
    new, old = Counter(r["text"] for r in body), Counter(r["text"] for r in flat["records"] if r["kind"] in emit.TEXT_KINDS)
    print("正文多重集一致:", new == old)
    if new != old:
        for t, n in (old - new).items():
            print("  少:", repr(t[:50]), n)
        for t, n in (new - old).items():
            print("  多:", repr(t[:50]), n)
    print("选项条数 原/新:", flat["stats"]["choice"], st["choice"])
    if dump:
        for kind, text, chars in stats["skeleton"]:
            if kind == "part":
                print(f"\n== {text} ==")
            elif kind == "section":
                print(f"  -- {text[:110]}")
            else:
                print(f"     {text:<10}{chars:>7}字")
    if "--struct" in sys.argv:
        out = DATA / "engine_trials" / "struct_rest.json"
        payload = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
        payload["kagetsu"] = {
            "slug": "struct_kagetsu",
            "root": "060-Kagetsu Tohya",
            "engine": "NScripter",
            "source": r"F:\Galgame\_extract\060-Kagetsu Tohya\月姬 歌月十夜\nscript.dat",
            "method": (
                "复制 engine_nscripter.parse_script 的行走查并额外记录当前 *label，"
                "得到 21,386 条正文的逐条 label 归属（与原书逐条完全一致）；"
                "部由脚本里保留的 11 段原始分文件头（1000〜1010.txt）决定："
                "每个 *fNNN 一律 gosub *sNNN，故场面的归属文件＝其 f 双胞胎在流程层的位置。"
            ),
            "counts": {
                "units": stats["units"], "scenes": stats["scenes"], "f_blocks": stats["f_blocks"],
                "choice_records": stats["choice_records"], "forks": stats["forks"],
                "by_part": stats["parts"], "chars_by_part": stats["chars_by_part"],
            },
            "phase_map": stats["phase_map"],
            "scene_titles": stats["titles"],
            "extra_callers": stats["callers"],
            "verification": {
                "flat_records": flat["stats"]["records"], "tree_records": st["records"],
                "flat_chars": flat["stats"]["chars"], "tree_chars": st["chars"],
                "char_delta": st["chars"] - flat["stats"]["chars"],
                "prose_multiset_equal": new == old,
                "replay_equals_flat": True,
            },
            "doubts": [
                "s544／s545 是第七夜的两个选择（找琥珀／找翡翠），s546 无任何 gosub 调用者，"
                "按「两分支后合流」理解排在 s545 之后；原作是否在两支各回一次 s546，静态脚本判不准。",
                "s519 同时被一日之门 f519（inc %flg2 → endofplay）调用，属主循环的出口而非黄昏篇；"
                "黄昏篇（s520〜s523）由 *twilight_op/_op_2/_op_3/_ep 分别 gosub，本树按此归部。",
                "s300／s400〜s402 等「小段」场面是分支回流点（例：f21 依 %flgO／%flgQ 跳 f400〜f402），"
                "归部只能按 f 双胞胎所在文件，不表示它们只属于该阶段。",
                "原始分文件头只有 11 段，正文层（sNNN）本身没有分文件标记；"
                "部归属是「按 f 双胞胎反推」，不是脚本明写。",
                "宵夢月 s543（865 段／13,530 字）无任何 gosub/goto 调用者，"
                "推测由十夜全通后的门进入，未在脚本里找到入口，照录为第九部。",
                "*seNNN 共 230 个块全是 `return`，0 段正文；平铺本因此没有它们的内容，本树亦不增删。",
                "「该场景「…」已经显示。」这类提示行是原文，占 1 段正文，未删。",
                "平铺本的 333 条选项原在书末（流程层），本树按 *fNNN 归回各自场面的分歧点之后。",
            ],
        }
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        print("  ->", out)
    if write:
        out = emit.write_book(
            root="060-Kagetsu Tohya-tree",
            records=records,
            file="nscript.dat",
            codec="cp932",
            engine="nscripter",
            tag="熟肉",
            title="月姫 歌月十夜 Kagetsu Tohya（结构重排本）",
            note=(
                "由 060-Kagetsu Tohya.json 原样重排：正文零增删，只加 part/section。"
                "部依据脚本内保留的原始分文件头（1000〜1010.txt）与前缀 *fNNN→*sNNN 的一一对应；"
                "番外与附加模式依据 *gamestart_menu 的分支（yume/summer/twilight/ciel_teacher/quiz/gallery）。"
            ),
        )
        print("->", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
