#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""068-11 Eyes: re-lay the flat book along the `.ks` jump graph.

What is wrong with the flat book
--------------------------------
`extract_kkz_11eyes.py` sorted the 410 scenario files by
`(int(digits in stem), stem)`.  The names are `000.txt` … `999.txt` **plus**
letter families (`y01`, `m01`, `k01`, `s01`, `t01`, `h01`, `r01`, `v01` …).
Stripping the non-digits turns `y01` into `01`, so `001.txt`, `y01.txt`,
`h01.txt`, `k01.txt`, `m01.txt`, `r01.txt`, `s01.txt`, `t01.txt` and `v01.txt`
all collapse onto one key and the book came out round-robin:

    000, 001, h01, k01, m01, r01, s01, t01, test.ks, v01, y01, 002, h02, …

That is why the book has 402 scene headings and no reading order at all.

What the scripts say
--------------------
Every file starts with `*start|<title>` and carries `;FILEID=<id>`, and the
flow is written in KAG `[next storage="NNN.txt"]` / `[seladd]` / `condex=`
directives, so the graph is readable without guessing:

    000 → 001 → … → 228      main line; 12 `v*` interludes are spliced in by
                             the predecessor's own [next] (016→v01→017,
                             042→v02→043, … 215→v11→216)
    228「知道真相」 branches three ways:
        232-237 美鈴 / 238-242 菊理 / 243-247 栞   — all three end at 248
    248「分岐点」 is the hub: [next] → 232/238/243 **and** 249 (condex)
    249-256 由佳 → v12 → 257-272 終盤 → 272「终结」 branches by flag to
        901/902/903 → 904 → 905(由佳)/907(美鈴)/909(雪子) → 933
    933 → 911 (condex): the 菊理 route 911-934 is a second main line with its
        own entry script `start_kukuri.ks`
    y/m/k/s/t/h/r = eight standalone episode sets (由佳/美鈴/菊理/栞/賢久/雪子/
        リーゼロッテ).  Every one of them ends in `[終了]`, and across all 410
        files **no** `storage=` edge points at any of them: they are launched
        from a menu, not from the story.  Their grouping here follows
        `;FILEID` and the scenarist's own `;◇関連ファイルNNN.txt` notes.

Conservation: the 48,949 body records are re-emitted verbatim (multiset equal,
0 chars difference); only `part` / `section` records are added.

Usage:
    python build_11eyes_tree.py              # conservation check + subtotals
    python build_11eyes_tree.py --dump       # skeleton
    python build_11eyes_tree.py --write      # write 068-11 Eyes-tree.json
    python build_11eyes_tree.py --plan       # print the plan + edge audit
"""
from __future__ import annotations

import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import emit  # noqa: E402
import extract_kkz_11eyes as X  # noqa: E402

DATA = TOOLS.parent / "data"
RECORD = DATA / "nitro_records" / "068-11 Eyes.json"
OUT = DATA / "nitro_records" / "068-11 Eyes-tree.json"
CACHE = Path(os.environ.get("TEMP", ".")) / "kkz_cache" / "11eyes"

CMD = re.compile(r"\[(next|jump|link|call|seladd)\b([^\]]*)\]", re.I)
STO = re.compile(r"storage\s*=\s*\"?([A-Za-z0-9_.]+\.(?:txt|ks))", re.I)
RELATED = re.compile(r"関連ファイル\s*([0-9a-z]+\.(?:txt|ks))")
FILEID = re.compile(r";\s*FILEID\s*=\s*(\S+)")

# numeric scripts that are not part of the 000-228 chain but are entered from
# it and read inline: 999「Cyberiad・battle」 sits between 125 and 126.
INLINE_EXTRA = {"999"}

CN = "〇一二三四五六七八九"


def cn(n: int) -> str:
    """1..99 -> 一 / 十 / 十一 / 二十 / 二十七 …"""
    if n < 10:
        return CN[n]
    if n < 20:
        return "十" + (CN[n - 10] if n > 10 else "")
    if n < 100:
        return CN[n // 10] + "十" + (CN[n % 10] if n % 10 else "")
    return str(n)


# 共通线的 12 段：以 12 段 v 间章的插入点为界，间章本身收在段尾。
SEG_TAG = [
    ("赤之夜与相遇", "赤い夜、由佳との出会い、最初の黒騎士。"),
    ("被扭曲的日常・转校生", "017「被扭曲的日常」から。転校生・栞の登場と最初の戦い、042「绝路逢生」まで。"),
    ("伙伴集结", "美鈴・菊理・雪子が仲間に加わる 043-055。055「能亲手守护的东西」。"),
    ("雪子与古拉", "栞の加入、049「狂乱再袭」、073「黑骑士古拉」から 079「考现学部的同伴们」。"),
    ("训练与贤久", "080「和由佳的放学约会」、084「名为贤久的男人」、091「念动发火能力」。"),
    ("依文蒂雅战", "094「贤久和雪子」から 100-108 の依文蒂雅戦、108「死亡的预感」。"),
    ("复活与魔术师", "109「致命一击的代价」から 110「复活」、128「黑骑士阿凯提亚」、130「和魔术师的攻防」。"),
    ("探索与丝佩碧雅", "135「在屋顶的菊理」、136「金眼的魔王」、139「黑骑士丝佩碧雅」。"),
    ("日常与依拉战", "140-159 の日常回、160「二刀流」から 165「合流」の依拉戦。"),
    ("休养与特训", "166「休养」、173「草壁之血」、175「在杂木林里」、186 まで。"),
    ("真相", "187「维拉德与莉泽洛特的关系」から 210「魔女莉泽洛特」、214「禁书目录圣省」、215「64年前的战斗」。"),
    ("地狱降临・知道真相", "216「纠缠的谜团」、226「地狱降临」、228「知道真相」＝三线岔口。"),
]

SEG_NOTE = {
    1: ("　分章依据：本作没有「第N章」标记（全 410 个脚本里零命中），但每个脚本头都是 "
        "`*start|<标题>` + `;FILEID=<id>`，流程写在 KAG 的 `[next storage=…]` 里。"
        "数字编号 000-228 是主线单链，12 段 `v*`（ヴェラード视点间章）由前一幕的 `[next]` "
        "精确插入（016→v01→017、042→v02→043、055→v03→056、079→v04→080、093→v05→094、"
        "108→v06→110、134→v07→135、139→v08→140、165→v09→166、186→v10→187、215→v11→216），"
        "本树就以这 12 个插入点把共通线切成十二段，间章收在段尾。"),
}

# 共通线之后：分歧点 → 三条线 → 回流点 → 由佳线 → 终盘 → 结局 → 菊理编 → 番外
PARTS = [
    ("m_route", "分歧点之后①　美铃线　232-237",
     "　228「知道真相」的 `[next]` 同时指向 232/238/243，即三条线的岔口。"
     "232-237 是美铃线：232 的 `condex` 分流到 233 或 236，两路都收在 248；"
     "235「在杂木林野战」之后是 `badend.ks`。本树按「分歧点 → 各线 → 回流点」排，共用段只印一次。"),
    ("k_route", "分歧点之后②　菊理线　238-242",
     "　238 的 `condex` 分流到 240 或 239；240 再分 241「杀死所爱的人」／242「无法替代的心情」，"
     "全部汇到 248。"),
    ("s_route", "分歧点之后③　栞线　243-247",
     "　243 的 `condex` 分流到 244 或 246；244 再分 245「解除栞的封印」／246「拒绝栞的心愿」，"
     "汇到 248。"),
    ("y_route", "回流点 248 与由佳线　248-256",
     "　248「分岐点」是回流枢纽：它的 `[next]` 又指回 232/238/243，同时给出 249（`condex`）——"
     "三条线打完都会回到这一幕再选下一条，故本树把它印在三条线之后、由佳线之前，只印一次。"
     "249-256 是由佳线（249「嫉妒与独占欲」、250「幻灯结界」、253-254「与由佳结合」、"
     "255「通向幸福的彼端」、256「真实」），256 之后接 v12 再进终盘。"),
    ("finale", "终盘　257-272",
     "　五条线合流后的共用段，`[next]` 单链到 272「终结」。259/264/266 各有一个通向 "
     "`badend.ks` 的死亡分支（261「承受黑龙之炎」、265「如同虫一般」、267「真正的黑暗」）；"
     "badend.ks 没有正文，只是失败画面，不进书。"),
    ("endings", "结局　900-910・933",
     "　272 的 `[next]` 是三条 `condex` 分支 901「由佳所期望的日子」／902「和解」／"
     "903「雪子所期望的日子」，外加默认 900「终结的对岸」；四者都汇到 904「真正期待的日常」，"
     "904 再按旗标分到 905(由佳)／907(美铃)／909(雪子) 的三段个人尾声（906・908・910），"
     "最后统一进 933「缺失了的平稳」。"),
    ("kukuri", "菊理编（另一条主线）　911-934",
     "　入口不在 000-272 的链上，而是单独的 `start_kukuri.ks`（正文只有一行 "
     "`[jump storage=\"911.txt\"]`，标题「菊理」）。911「神之眼」→912「真正的觉醒」→"
     "913「菊理的过去」→922「中心时点」→927「栞的眼睛」→928「真正的幸福」→"
     "929-932（有菊理的世界→爱→结合两天）→934「一如既往」；928 另有 `condex` 直通 934＝普通结局。"),
    ("h", "番外　雪子编　h01-h07",
     "　独立短篇：每篇 `*start` 起、`[終了]` 收，全 410 个脚本里没有任何 `storage=` 指向 h*，"
     "说明它由菜单启动而不是主线分支。h03 注释写着「関連ファイルt06.txt」、h05 写「関連ファイルt21.txt」、"
     "h06 写「関連ファイルt22.txt」，与贤久编互为表里；h07「爱已凝聚了，而凝聚之后迎来死亡」是这条线的结局。"),
    ("t", "番外　贤久编　t01-t25",
     "　田島賢久视点：t01「亲近」起，t23 的 `condex` 直接接 h07，即与雪子编合流。"
     "t05「贤久和彩子的关系」→t06「贤久的告白」（`condex` 分 t07/t08）→t11「雪子的回复」→"
     "t18「在一切都结束之后」→t21「最后的烟云」→t22「内在的魔鬼」→t25「冲动与情欲的结果」。"),
    ("y", "番外　由佳编　y01-y07",
     "　水奈瀬ゆか：y01「由佳的思念」、y02「为了所爱的人」、y03「侵蚀由佳的恶梦」、"
     "y04「绫女园集团恐怖事件」、y05「由佳的孤独」、y07「越过电话的心跳加速」"
     "（该文件 `;FILEID=a07`，是从 a 系列改名的痕迹）。"),
    ("m", "番外　美铃编　m01-m12",
     "　草壁美鈴：m01「美铃的回想」、m02「草壁五宝」、m03「美铃的梦」、m05「拳与剑」、"
     "m08「美铃的幸福是」、m09「草壁之血」、m10「背叛」、m12「强化锻炼」。"
     "m11 的 `;FILEID=a04`、m12 是 `a05`，同样是从 a 系列改名的痕迹。"),
    ("k", "番外　菊理编・短篇　k01-k07",
     "　橘菊理：k01「由佳与菊理的梦」、k02「彩子与贤久」、k03「由佳的苦恼」、"
     "k04「圣乔治的宿命」、k05「万魔图书馆」、k06「龙之死」、k07「濒死危机」（k07 的 `;FILEID=a02`）。"
     "与第八部的菊理主线是两回事。"),
    ("s", "番外　栞编　s01-s11",
     "　百野栞：s01「黑骑士之六人」、s02「丝佩碧雅的内心」、s03「对峙」、s04「黑骑士存在的理由」、"
     "s05「丝佩碧雅的决心」、s06「禁书目录圣省的少女」、s07「百野栞的力量」、s09「最强的女术士」、"
     "s10「了结」、s11「阿瓦莉提亚的思念」。s03 的注释「関連ファイル139.txt」把它钉在 139 幕附近。"),
    ("r", "番外　莉泽洛特编　r01-r11",
     "　リーゼロッテ／ヴェラード：r01「在水晶之中」（注释「関連ファイル038.txt」）、"
     "r02「在赤之夜」（`;●次シナリオ　000`）、r04「黑暗时代」、r05「魔术师马克西米利安」、"
     "r06「从恶梦中觉醒」、r07「对立」、r08「维拉德之死」、r09「决死」、r10「魔女的心愿」、"
     "r11「八百年的孤独」。"),
    ("appendix", "附　测试与未使用脚本",
     "　`start.ks`／`debug_start.txt`（调试菜单）、`test*.ks`（引擎测试）、`cvtes.txt`"
     "（クロスビジョン测试）、`full_cv.txt`。它们带少量正文，按「一个字都不许删」照收在这一部；"
     "`badend.ks` 与 `test_scene.ks` 没有正文，故只是在这里列个名。"),
]

# 关键岔口上的手写标记；其余分流由 build() 按 [next] 边自动标。
SCENE_NOTE = {
    "228": "▸ 分歧点：本幕的 [next] 同时指向 232（美铃线）／238（菊理线）／243（栞线）。"
           "三条线各自走完都回到 248「分岐点」，再开由佳线 249。",
    "248": "▸ 回流点：三条线的出口都在这里，本幕又指回 232/238/243，并给出 249（condex）。"
           "本树把 248 印在三条线之后、由佳线之前，只印一次。",
    "272": "▸ 结局分歧：本幕按旗标分向 901（由佳所期望的日子）／902（和解）／903（雪子所期望的日子），"
           "默认 900（终结的对岸）；四条都汇到 904。",
    "928": "▸ 分歧：929-932「有菊理的世界」是菊理编的真结局（condex），934「一如既往」是普通结局。",
    "016": "▸ 从这里起，主线上每隔若干幕插一段 `v*` 间章（ヴェラード视点）；"
           "插入位置由前一幕的 [next] 决定，不是本树编的。",
    "125": "▸ 本幕后接 999「Cyberiad・battle」，再回 126。",
}


def branch_note(fi: dict) -> str:
    """「▸ 分流」 marker for a scene with more than one exit."""
    tg = []
    for e in fi["edges"]:
        if e["commented"] or e["cmd"] not in ("next", "jump", "seladd"):
            continue
        t = Path(e["to"]).stem
        if t not in tg:
            tg.append(t)
    if len(tg) < 2:
        return ""
    shown = ["badend.ks（失败画面，无正文）" if t == "badend" else t for t in tg]
    return "▸ 分流：[next] → " + " ／ ".join(shown)


def load_files() -> dict[str, dict]:
    """Parse every scenario file once: title, body records, edges, FILEID."""
    files: dict[str, dict] = {}
    for p in sorted(CACHE.glob("*")):
        if not p.is_file():
            continue
        m = re.match(r"scenario__(.+)\.(txt|ks)$", p.name)
        if not m:
            continue
        stem = m.group(1)
        recs, _st = X.parse_file(p)
        raw = p.read_bytes().decode("utf-16-le", "replace").lstrip("\ufeff")
        title, body = "", list(recs)
        if body and body[0]["kind"] == "section":
            title = body[0]["text"]
            body = body[1:]
        edges = []
        for line in raw.splitlines():
            s = line.strip()
            commented = s.startswith(";")
            for mm in CMD.finditer(s):
                sm = STO.search(mm.group(2))
                if sm:
                    edges.append({"cmd": mm.group(1).lower(), "to": sm.group(1),
                                  "cond": "condex" in mm.group(2).lower(),
                                  "commented": commented})
        fid = FILEID.search(raw)
        files[stem] = {
            "id": stem, "name": p.name, "title": title, "recs": body,
            "edges": edges, "fileid": fid.group(1) if fid else "",
            "related": RELATED.findall(raw),
            "chars": sum(len(r["text"]) for r in body),
        }
    return files


def numeric(fid: str) -> int | None:
    return int(fid) if fid.isdigit() else None


def plan(files: dict[str, dict]) -> list[tuple[str, str, list[str]]]:
    """(spec, tag, [file id …]) in reading order."""
    num = {f: numeric(f) for f in files}

    def rng(a: int, b: int) -> list[str]:
        return [f for f in sorted(files, key=lambda x: (num[x] is None, num[x] or 0))
                if num[f] is not None and a <= num[f] <= b]

    ins: dict[str, list[str]] = {}
    for fid, fi in files.items():
        for e in fi["edges"]:
            if e["commented"]:
                continue
            t = Path(e["to"]).stem
            if t in files and files[t]["recs"] and (
                    numeric(t) is None or t in INLINE_EXTRA):
                ins.setdefault(fid, []).append(t)

    woven: list[str] = []
    for fid in rng(0, 228):
        woven.append(fid)
        for v in sorted(ins.get(fid, [])):
            if v in files and v not in woven:
                woven.append(v)
    # 12 segments, each closed by its v-interlude
    segs: list[list[str]] = []
    cur: list[str] = []
    for fid in woven:
        cur.append(fid)
        if re.fullmatch(r"v\d+", fid):
            segs.append(cur)
            cur = []
    if cur:
        segs.append(cur)

    out: list[tuple[str, str, list[str]]] = []
    for i, seg in enumerate(segs, 1):
        last = seg[-2] if re.fullmatch(r"v\d+", seg[-1]) and len(seg) > 1 else seg[-1]
        tag = f"共通线　{cn(i)}　{seg[0]}-{last}　{SEG_TAG[i - 1][0]}"
        out.append((f"seg{i}", tag, seg))

    groups = {
        "m_route": rng(232, 237),
        "k_route": rng(238, 242),
        "s_route": rng(243, 247),
        "y_route": rng(248, 256) + [v for v in sorted(ins.get("256", [])) if v in files],
        "finale": rng(257, 272),
        "endings": rng(900, 910) + rng(933, 933),
        "kukuri": [f for f in rng(911, 999) if f not in ("999", "933")],
        "h": [f for f in files if re.fullmatch(r"h\d+", f)],
        "t": [f for f in files if re.fullmatch(r"t\d+", f)],
        "y": [f for f in files if re.fullmatch(r"y\d+", f)],
        "m": [f for f in files if re.fullmatch(r"m\d+", f)],
        "k": [f for f in files if re.fullmatch(r"k\d+", f)],
        "s": [f for f in files if re.fullmatch(r"s\d+", f)],
        "r": [f for f in files if re.fullmatch(r"r\d+", f)],
    }
    placed = {f for g in [*[s for _p, _t, s in out], *groups.values()] for f in g}
    groups["appendix"] = [f for f in files if f not in placed]
    for key in ("h", "t", "y", "m", "k", "s", "r", "appendix"):
        groups[key] = sorted(groups[key], key=lambda x: (num[x] is None, num[x] or 0, x))
    for spec, tag, _note in PARTS:
        out.append((spec, tag, groups[spec]))
    return out


def build() -> tuple[list[dict], dict]:
    files = load_files()
    groups = plan(files)
    records: list[dict] = []
    skeleton: list[tuple[str, str, int]] = []
    ledger = []

    def section(text: str) -> None:
        records.append({"kind": "section", "speaker": "", "text": text})
        skeleton.append(("section", text, 0))

    def part(title: str) -> None:
        records.append({"kind": "part", "speaker": "", "text": title})
        skeleton.append(("part", title, 0))

    notes = {f"seg{i}": SEG_NOTE.get(i, "") for i in range(1, 13)}
    notes.update({spec: note for spec, _tag, note in PARTS})

    for idx, (spec, tag, ids) in enumerate(groups, 1):
        ids = [f for f in ids if f in files]
        nrec = sum(len(files[f]["recs"]) for f in ids)
        nchar = sum(files[f]["chars"] for f in ids)
        ledger.append({"part": f"p{idx:02d}", "spec": spec, "scenes": len(ids),
                       "records": nrec, "chars": nchar, "files": list(ids)})
        part(f"第{cn(idx)}部　{tag}（{len(ids)} 幕 / {nrec} 段 / {nchar} 字）")
        body_note = notes.get(spec, "")
        if spec.startswith("seg") and spec != "seg1":
            body_note = "　" + SEG_TAG[int(spec[3:]) - 1][1]
        if len(ids) > 1 and re.fullmatch(r"v\d+", ids[-1]):
            span = f"{ids[0]}-{ids[-2]}（另有间章 {ids[-1]}）"
        else:
            span = f"{ids[0]}-{ids[-1]}"
        section(f"本部 {len(ids)} 幕 / {nrec} 段 / {nchar} 字，脚本 {span}。"
                + (body_note or ""))
        for fid in ids:
            fi = files[fid]
            head = fi["title"] or fi["fileid"] or fid
            section(f"{head}（{fi['name'][10:]}）")
            note = SCENE_NOTE.get(fid, "")
            if note:
                section(note)
            else:
                br = branch_note(fi)
                if br:
                    section(br)
            records.extend(fi["recs"])
            skeleton.append(("scene", fid, fi["chars"]))
    return records, {"ledger": ledger, "skeleton": skeleton, "files": files}


def verify(records: list[dict]) -> dict:
    d = json.loads(RECORD.read_text(encoding="utf-8"))
    body = [r for r in records if r["kind"] in emit.TEXT_KINDS]
    st = emit.stats(body)
    got = Counter((r["kind"], r.get("speaker", ""), r["text"]) for r in body)
    want = Counter((r["kind"], r.get("speaker", ""), r["text"])
                   for r in d["records"] if r["kind"] in emit.TEXT_KINDS)
    return {
        "flat_records": d["stats"]["records"],
        "flat_chars": d["stats"]["chars"],
        "tree_records": st["records"],
        "tree_chars": st["chars"],
        "char_delta": st["chars"] - d["stats"]["chars"],
        "prose_multiset_equal": got == want,
        "missing": [k for k in (want - got)][:3],
        "extra": [k for k in (got - want)][:3],
        "parts": sum(1 for r in records if r["kind"] == "part"),
        "sections": sum(1 for r in records if r["kind"] == "section"),
    }


def main() -> int:
    records, led = build()
    rep = verify(records)
    print(f"原书  {rep['flat_records']} 段 / {rep['flat_chars']} 字")
    print(f"新书  {rep['tree_records']} 段 / {rep['tree_chars']} 字   差 {rep['char_delta']:+d} 字")
    print(f"part {rep['parts']} 条，section {rep['sections']} 条")
    for row in led["ledger"]:
        ids = row["files"]
        print(f"  {row['part']} {row['spec']:<9} {row['scenes']:>3} 幕 "
              f"{row['records']:>6} 段 {row['chars']:>7} 字  "
              f"{ids[0] if ids else '-'}..{ids[-1] if ids else '-'}")
    print("正文多重集一致:", rep["prose_multiset_equal"])
    if not rep["prose_multiset_equal"]:
        for k in rep["missing"]:
            print("  少:", k[0], repr(k[2][:60]))
        for k in rep["extra"]:
            print("  多:", k[0], repr(k[2][:60]))

    if "--plan" in sys.argv:
        files = led["files"]
        print("\n== [next] 边审计（数字主线，逆流=号数倒退）==")
        bad = 0
        for fid in sorted(files, key=lambda x: (numeric(x) is None, numeric(x) or 0)):
            if numeric(fid) is None:
                continue
            for e in files[fid]["edges"]:
                if e["commented"]:
                    continue
                tn = numeric(Path(e["to"]).stem)
                if tn and tn < numeric(fid):
                    bad += 1
                    print(f"  {fid} -> {Path(e['to']).stem}")
        print(f"  逆流边 {bad} 条")
        indeg = Counter(Path(e["to"]).stem for f in files for e in files[f]["edges"]
                        if not e["commented"])
        orphan = [f for f in sorted(files, key=lambda x: (numeric(x) is None,
                                                          numeric(x) or 0, x))
                  if indeg[f] == 0 and numeric(f) is None]
        print("\n== 无入边的字母族脚本（菜单启动）==")
        print("  " + " ".join(orphan))

    if "--dump" in sys.argv:
        for kind, text, ch in led["skeleton"]:
            if kind == "part":
                print(f"\n== {text} ==")
            elif kind == "scene":
                print(f"    {text:<10} {ch:>6}字")
            else:
                print(f"  -- {text[:130]}")

    if "--write" in sys.argv:
        out = emit.write_book(
            root="068-11 Eyes-tree",
            records=records,
            file="补丁/解密补丁/11eyes_chs.xp3",
            codec="utf-16le",
            engine="kirikiri",
            tag="熟肉",
            title="11eyes 罪与罚与赎罪的少女（树状重排本）",
            note=(
                "由 068-11 Eyes.json 原样重排：正文零增删（多重集逐条一致，字数差 0），只加 part/section。"
                "原书按「文件名去掉非数字后取整数」排序，y01/h01/k01 与 001 撞号，402 幕被轮流摊平；"
                "本树改按 KAG 的 [next storage=…] 图排：共通线 000-228（12 段 v 间章按边插入，"
                "以间章为界分十二段）→ 228 三路分支（美铃 232-237／菊理 238-242／栞 243-247）→ "
                "回流点 248 → 由佳线 249-256 → 终盘 257-272 → 结局 900-933 → 菊理编 911-934；"
                "y/m/k/s/t/h/r 八组是 [終了] 收尾、无入边的独立短篇，按 ;FILEID 与作者注释「関連ファイル」"
                "单列番外。"
            ),
        )
        print("->", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
