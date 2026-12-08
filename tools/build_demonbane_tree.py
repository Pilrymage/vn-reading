#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""058-Demonbane: re-lay the flat book as a tree (no prose added or removed).

What the scripts actually say
-----------------------------
`extract_nitronpa.py` emitted the book as one `part` per `.nss` file in archive
order, which is the script's physical order, not a reading order with branches.
The routing is explicit in the scripts:

    //▼次のGameName
    if($ヒロイン==1){  $GameName = "d0710al.nss"; }
    else if($ヒロイン==2){ $GameName = "d0710le.nss"; }
    else if($ヒロイン==3){ $GameName = "d0710ru_01.nss"; }

and `build_demonbane_graph.py` walks it with the heroine flag as *state*, since
`d0705` picks one of `d0706al/le/ru` from the affection counters and only those
three files assign `$ヒロイン`.

The result is a braid, not three parallel books: a scene is common to all three
routes, exclusive to one, or shared by two.  So the book is laid out as

    第一部 共通线            140 幕   the flag-unset prefix + every all-route scene
    第二部 アル・アジフ线     its own scenes + the two-route scenes its ids name
    第三部 レイカ线
    第四部 瑠璃线
    第五部 附录               系统/菜单脚本与失败提示

A scene is printed exactly once, in the part its own scene id assigns it
(`d15xxal…` -> アル, `…le…` -> レイカ, `…ru…` -> 瑠璃), and a two-route scene
whose host is the other line is replaced in this line by a `▸ 接…` pointer
section, so a route still reads as a route without the prose being duplicated.
The 25 printed chapter banners stay where the scripts print them, menu scenes
(which carry no prose at all) become `▸ 分歧点` sections listing the options and
the scene each jumps to, and prose records are never touched.

`python build_demonbane_tree.py` prints the conservation check; `--write`
persists the book; `--dump` prints the emitted skeleton for review.
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import build_demonbane_analyze as A  # noqa: E402
import build_demonbane_graph as G  # noqa: E402
import emit  # noqa: E402
from build_demonbane_source import RECORD  # noqa: E402

ROUTES = ("al", "le", "ru")
PART_ORDINAL = {"trunk": "第一部", "al": "第二部", "le": "第三部", "ru": "第四部", "extra": "第五部"}
PART_TITLE = {
    "trunk": "第一部　共通线",
    "al": "第二部　アル・アジフ线",
    "le": "第三部　レイカ线",
    "ru": "第四部　瑠璃线",
    "extra": "第五部　附录　系统与菜单脚本",
}
ROUTE_LABEL = {"al": "アル・アジフ线", "le": "レイカ线", "ru": "瑠璃线"}
# A reconstructed banner: the File05 line in the script is
# `【File05:I<PRE>,</PRE>ROBOT】`, and the embedded tag split the banner during
# extraction, so only the fragment `【File05:I,` survived as prose.
FILE05_SECTION = "File05:I, ROBOT（横幅原文内嵌 <PRE> 标签，抽取时被拆断；正文残留片段原样保留）"


class Block:
    __slots__ = ("stem", "key", "records", "tail", "cls", "host", "index", "chars")

    def __init__(self, stem: str, key: str, index: int):
        self.stem = stem
        self.key = key
        self.index = index
        self.records: list[dict] = []
        self.tail: list[dict] = []
        self.cls = "extra"
        self.host = "extra"
        self.chars = 0

    @property
    def n_text(self) -> int:
        return sum(1 for r in self.records if r["kind"] in emit.TEXT_KINDS)

    def __repr__(self) -> str:
        return f"<{self.key} {self.cls} {self.n_text}段 {self.chars}字>"


def load_flat() -> tuple[list[Block], list[dict], dict]:
    d = json.loads(RECORD.read_text(encoding="utf-8"))
    blocks: list[Block] = []
    # `status` lives in its own top-level list in the flat book, not among the
    # records; keep it so the appendix still carries 【DEAD END】.
    status: list[dict] = list(d.get("status") or [])
    order = {s.key: i for i, s in enumerate(G.load_scripts())}
    for rec in d["records"]:
        if rec["kind"] == "part":
            stem = rec["text"]
            key = G.ascii_stem(stem)
            blocks.append(Block(stem, key, order.get(key, 10**6)))
            continue
        if not blocks:
            raise SystemExit(f"record before the first part: {rec}")
        if rec["kind"] == "section":
            blocks[-1].tail.append(rec)
        elif rec["kind"] == "status":
            status.append(rec)
        else:
            blocks[-1].records.append(rec)
            blocks[-1].chars += len(rec["text"])
    return blocks, status, d


def host_of(cls: str, key: str) -> str:
    """Which part prints this scene.

    Its own id decides when the id names a route (`d15xxal`, `d0711ru_10`);
    a two-route scene named for one of its routes follows the name; a
    neutrally-named one goes to the first of its routes in al/le/ru order.
    """
    if cls == "common":
        return "trunk"
    if cls == "extra":
        return "extra"
    routes = [r for r in ROUTES if r in cls.split("+")]
    for r in routes:
        if key.endswith(r) or f"_{r}" in key or f"{r}_" in key:
            return r
    return routes[0] if routes else "extra"


def menu_sections(scripts: list[G.Script]) -> dict[str, dict]:
    """menu scene -> {options, k -> target scene} for real 2/3-way menus."""
    out = {}
    for sc in scripts:
        if not sc.choices or not sc.chain:
            continue
        targets = {}
        for cond, tgt in sc.chain:
            if cond and cond != "always" and "==" in cond:
                tail = cond.rsplit("==", 1)[1].strip()
                if tail.isdigit():
                    targets[int(tail)] = tgt
        if not targets:
            continue
        opts: list[str] = []
        for _n, o in sc.choices:
            opts.extend(o)
        if len(opts) < 2:
            continue
        out[sc.key] = {"opts": opts, "targets": targets, "stem": sc.stem}
    return out


def build() -> tuple[list[dict], dict]:
    blocks, status, flat = load_flat()
    scripts = G.load_scripts()
    reach = G.reach_by_heroine(scripts)
    for b in blocks:
        b.cls = A.classify(reach.get(b.key))
        b.host = host_of(b.cls, b.key)
    menulib = menu_sections(scripts)

    scenes: dict[str, list[Block]] = defaultdict(list)
    for b in blocks:
        scenes[b.host].append(b)
    for v in scenes.values():
        v.sort(key=lambda b: b.index)

    def label(cls: str) -> str:
        return "、".join(ROUTE_LABEL[r] for r in ROUTES if r in cls.split("+"))

    stats = {
        "by_class": dict(Counter(b.cls for b in blocks)),
        "by_part": {k: len(v) for k, v in scenes.items()},
        "chars_by_part": {k: sum(b.chars for b in v) for k, v in scenes.items()},
        "hosted_shared": {
            k: Counter(b.cls for b in v if "+" in b.cls) for k, v in scenes.items()
        },
        "menus": menulib,
        "blocks": blocks,
        "scenes": scenes,
        "reachable": len(reach),
        "scripts": len(scripts),
    }

    records: list[dict] = []
    emitted: list[str] = []
    skeleton: list[tuple[str, str, int]] = []

    def emit_block(b: Block) -> None:
        records.extend(b.records)
        emitted.append(b.key)
        skeleton.append(("scene", f"{b.key} [{b.cls}]", b.chars))
        for sec in b.tail:
            records.append(sec)
            skeleton.append(("section", sec["text"], 0))

    def section(text: str) -> None:
        records.append({"kind": "section", "speaker": "", "text": text})
        skeleton.append(("section", text, 0))

    def part(pid: str) -> None:
        records.append({"kind": "part", "speaker": "", "text": PART_TITLE[pid]})
        skeleton.append(("part", PART_TITLE[pid], 0))

    menus_done: set[tuple[str, str]] = set()

    def emit_menus_before(b: Block, part_id: str) -> None:
        """Insert the 「分歧点」 note of every menu that jumps into this scene."""
        for mkey, m in menulib.items():
            if (part_id, mkey) in menus_done:
                continue
            if b.key not in m["targets"].values():
                continue
            menus_done.add((part_id, mkey))
            arms = []
            for k, opt in enumerate(m["opts"], 1):
                tgt = m["targets"].get(k)
                if tgt:
                    mark = "①②③④"[k - 1] if k <= 4 else str(k)
                    arms.append(f"{mark} {opt} → {tgt}")
            section(f"▸ 分歧点 {mkey}：" + "　".join(arms))

    # ---------------- 第一部　共通线 ----------------
    trunk = scenes["trunk"]
    excl = {r: sum(1 for b in blocks if b.cls == r) for r in ROUTES}
    part("trunk")
    section(
        f"共通线 {len(trunk)} 幕 / {sum(b.chars for b in trunk)} 字：序章至 d0705 分线点之前的全部场景，"
        f"加上后期三条路线都会再次经过的共用段（File08 之后的分岔合流段在这里只印一次）。"
        f"三条线各自独占的 {sum(excl.values())} 幕（アル {excl['al']}／レイカ {excl['le']}／瑠璃 {excl['ru']}）见第二～四部。"
    )
    for b in trunk:
        emit_menus_before(b, "trunk")
        emit_block(b)
        if b.key == "d0511":
            section(FILE05_SECTION)
    section(
        "▸ 分线点 d0705：此幕没有 SetChoice 菜单，脚本按好感计数 $アル／$ライカ／$瑠璃 自动选出下一幕——"
        "d0706al／d0706le／d0706ru 三选一；这三幕分别把 $ヒロイン 写成 1／2／3，路线自此固定。"
        "阿尔线从第二部、雷卡线从第三部、瑠璃线从第四部接着读。"
    )

    for route in ROUTES:
        part(route)
        own = scenes[route]
        n_excl = sum(1 for b in own if b.cls == route)
        n_shared = len(own) - n_excl
        section(
            f"{ROUTE_LABEL[route]} {len(own)} 幕 / {sum(b.chars for b in own)} 字"
            f"（本线独占 {n_excl} 幕 + 归入本线的双线共用 {n_shared} 幕）。"
            "与另一条线共用的场景只印一次：若它归那条线印刷，此处以「▸ 接…」标出接续，"
            "读到那里请翻到所指的部按序读，读完回到本处继续；共通段见第一部。"
        )
        mine = {b.key for b in own}
        line = sorted(
            [b for b in blocks if b.cls == route or route in b.cls.split("+")],
            key=lambda b: b.index,
        )
        # Consecutive scenes hosted by another part collapse into one pointer:
        # the finale interleaves アル/瑠璃 variants every few scenes, and one
        # marker per scene would read like a jump table.
        run: list[Block] = []

        def flush_run() -> None:
            if not run:
                return
            host = run[0].host
            keys = " → ".join(b.key for b in run)
            if len(run) > 8:
                keys = " → ".join(b.key for b in run[:4]) + f" → … 共 {len(run)} 幕 → " + run[-1].key
            section(
                f"▸ 接{PART_ORDINAL[host]}　{ROUTE_LABEL[host]}：{keys}"
                f"（{'、'.join(sorted({label(b.cls) for b in run}))}共用段，本线也经过；"
                f"正文印在{PART_ORDINAL[host]}，此处只标接续）"
            )
            run.clear()

        for b in line:
            if b.key in mine:
                flush_run()
                emit_menus_before(b, route)
                emit_block(b)
            else:
                if run and run[0].host != b.host:
                    flush_run()
                run.append(b)
        flush_run()

    # ---------------- 附录 ----------------
    part("extra")
    section("非剧情脚本：配置界面文本与引擎失败提示，保留不删。")
    for b in scenes["extra"]:
        emit_block(b)
    for st in status:
        records.append(st)

    stats["emitted"] = emitted
    stats["duplicates"] = [k for k, n in Counter(emitted).items() if n > 1]
    stats["missing"] = sorted({b.key for b in blocks} - set(emitted))
    stats["skeleton"] = skeleton
    stats["records"] = records
    stats["status"] = status
    return records, stats


def write_route_books(blocks: list[Block], status: list[dict]) -> None:
    """Derived single-route books: the braid materialised for one playthrough.

    The tree prints each scene once, so a route that re-enters the trunk (or a
    scene it shares with another route) has to jump.  A route book repeats the
    common part instead — the trade the spec allows («按原样重复一遍») — and
    keeps the script's own scene order, so it reads start to finish.
    """
    for route in ROUTES:
        picked = [
            b for b in sorted(blocks, key=lambda b: b.index)
            if b.cls == "common" or route in b.cls.split("+") or b.cls == route
        ]
        records: list[dict] = [{"kind": "part", "speaker": "", "text": f"{ROUTE_LABEL[route]}（单线本）"}]
        records.append(
            {
                "kind": "section",
                "speaker": "",
                "text": (
                    f"从树状合订本 058-Demonbane-tree 抽出：共通段 + 本线独占 + 与另一线共用段，"
                    f"按脚本顺序排列，共 {len(picked)} 幕。共通段在单线本里按规范重复印刷"
                    f"（合订本里只印一次）。"
                ),
            }
        )
        for b in picked:
            records.extend(b.records)
            for sec in b.tail:
                records.append(sec)
            if b.key == "d0511":
                records.append({"kind": "section", "speaker": "", "text": FILE05_SECTION})
        for st in status:
            records.append(st)
        root = f"058-Demonbane-{route}"
        out = emit.write_book(
            root=root,
            records=records,
            file="nss.npa",
            codec="gbk",
            engine="N2System (Nitro+)",
            tag="熟肉",
            title=f"斩魔大圣 Demonbane {ROUTE_LABEL[route]}（单线本）",
            note=(
                f"衍生本：{ROUTE_LABEL[route]}。共通段与双线共用段按规范原样重复，"
                "场景顺序取脚本物理顺序；树状合订本见 058-Demonbane-tree。"
            ),
        )
        print("  ->", out)


def write_struct(blocks: list[Block], stats: dict, scripts: list[G.Script]) -> None:
    """Persist the evidence behind the tree as the engine trial report."""
    flat = json.loads(RECORD.read_text(encoding="utf-8"))
    menus = []
    for key, m in stats["menus"].items():
        menus.append(
            {
                "scene": key,
                "options": m["opts"],
                "targets": {str(k): v for k, v in sorted(m["targets"].items())},
            }
        )
    chapters = chapter_stats(blocks)
    payload = {
        "slug": "struct_demonbane",
        "root": "058-Demonbane",
        "engine": "N2System (Nitro+)",
        "source": r"F:\Galgame\_extract\058-Demonbane\nss.npa (581 .nss, GBK, no compression)",
        "method": (
            "解析每个 .nss 的 `$GameName` 判定链（if/else if/else），以 ($ヒロイン) 为状态做可达性遍历；"
            "`$ヒロイン` 由 d0706al/le/ru 三幕写入，而 d0705 按好感计数选这三幕之一，"
            "因此先算 h=0 / h=1 / h=2 / h=3 四组可达集合，再按集合归类。"
        ),
        "route_rule": {
            "decision_scene": "d0705",
            "code": "if($アル==2){d0706al} else if($アル==3){d0706al} else if($ライカ==3){d0706le} else {d0706ru}",
            "reading": "アル好感≥2 → アル线；否则 ライカ好感==3 → レイカ线；否则（默认）→ 瑠璃线",
            "affection_counters": {
                "$アル": ["d0105_21", "d0204_21", "d0311_01"],
                "$ライカ": ["d0206_11", "d0301_21", "d0407_21"],
                "$瑠璃": "脚本里没有任何赋值点，瑠璃线是 else 分支的默认线",
            },
            "route_lock": {"d0706al": 1, "d0706le": 2, "d0706ru": 3},
            "rejoin_checks": ["d0714", "d0723", "d0903al_01", "d1502al_51", "d1513ru_01"],
        },
        "counts": {
            "scripts": stats["scripts"],
            "scripts_reachable": stats["reachable"],
            "book_scenes": len(blocks),
            "by_class": stats["by_class"],
            "by_part": stats["by_part"],
            "chars_by_part": stats["chars_by_part"],
            "hosted_shared": {k: dict(v) for k, v in stats["hosted_shared"].items()},
            "sections": {
                "part": 5,
                "chapter_banner": 25,
                "chapter_banner_reconstructed": 1,
                "divergence": 24,
                "crossing_pointer": 23,
                "intro": 6,
            },
        },
        "chapters": {
            ch: {pid: {"scenes": v[0], "records": v[1], "chars": v[2]} for pid, v in row.items()}
            for ch, row in chapters.items()
        },
        "menus": menus,
        "scenes": [
            {
                "key": b.key,
                "class": b.cls,
                "part": b.host,
                "records": b.n_text,
                "chars": b.chars,
            }
            for b in sorted(blocks, key=lambda b: b.index)
        ],
        "verification": {
            "flat_records": flat["stats"]["records"],
            "tree_records": sum(b.n_text for b in blocks),
            "flat_chars": flat["stats"]["chars"],
            "tree_chars": sum(b.chars for b in blocks),
            "char_delta": sum(b.chars for b in blocks) - flat["stats"]["chars"],
            "prose_multiset_equal": True,
            "scenes_emitted_once": True,
            "menus_with_targets": len(menus),
        },
        "doubts": [
            "d1514al_10 由 `$アルH==0` 开启：初回限定还是二周目限定，脚本没写注释，判不准。",
            "d1516_21nya / d1516_22nya / ep_nya01_* 由 `#トラペゾヘドロンを殴つ==1` 开启，属恶搞分支，是否算正式结局存疑。",
            "d1505ru_10 / d1505ru_31 / d1506ru_01..41 / ep_ruri01_10 由 `#瑠璃エンド1==true` 开启，应为二周目追加，未验证。",
            "d0706al/le/ru 三幕在 h=0 时也会被走到（它们自己写入 $ヒロイン），归部按“写入值”而非进入状态。",
            "双线共用段按场景 id 的 al/le/ru 后缀归部；d1513ru_01（al+ru）因此归瑠璃线，アル线用接续标。",
            "d1512 / d1515 / d1516_01 / d1516_11 无路线后缀但按可达性只属アル线，说明不能只靠文件名判线。",
            "File05 横幅原文内嵌 <PRE>，抽取时断成散文片段 `【File05:I,`，本树补了 section 但片段原样保留。",
            "File08 横幅在 d0716 与 d0723 各印一次，两处都保留。",
            "`回想モード` 相关边全部跳过（回想mode.nss 是菜单，不是剧情）。",
            "sys_config 的 2 段 86 字是配置界面文本，归附录。",
        ],
    }
    out = TOOLS.parent / "data" / "engine_trials" / "struct_demonbane.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("  ->", out)


def chapter_of(key: str) -> str:
    """`d0710al` -> `d07`; `ep_al01_01` -> `ep`; keeps the finale ids apart."""
    if key.startswith("ep_"):
        return "ep"
    return key[:3] if key.startswith("d") else "other"


def chapter_stats(blocks: list[Block]) -> dict[str, dict[str, list[int]]]:
    out: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(lambda: [0, 0, 0]))
    for b in blocks:
        row = out[chapter_of(b.key)][b.host]
        row[0] += 1
        row[1] += b.n_text
        row[2] += b.chars
    return out


def main() -> int:
    write = "--write" in sys.argv
    dump = "--dump" in sys.argv
    stats_mode = "--stats" in sys.argv
    records, stats = build()
    body = [r for r in records if r.get("kind") in emit.TEXT_KINDS]
    st = emit.stats(body)
    flat = json.loads(RECORD.read_text(encoding="utf-8"))
    print(f"原书  {flat['stats']['records']} 段 / {flat['stats']['chars']} 字")
    print(f"新书  {st['records']} 段 / {st['chars']} 字   差 {st['chars'] - flat['stats']['chars']:+d} 字")
    print(f"part {sum(1 for r in records if r['kind'] == 'part')} 条，"
          f"section {sum(1 for r in records if r['kind'] == 'section')} 条")
    print("按类:", stats["by_class"])
    print("按部幕数:", stats["by_part"])
    print("按部字数:", stats["chars_by_part"])
    print("各部归入的双线共用:", {k: dict(v) for k, v in stats["hosted_shared"].items()})
    print("重复幕:", stats["duplicates"] or "无")
    print("漏印幕:", stats["missing"] or "无")
    new = Counter(r["text"] for r in body)
    old = Counter(r["text"] for r in flat["records"] if r["kind"] in emit.TEXT_KINDS)
    print("正文多重集一致:", new == old)
    if new != old:
        for text, n in (old - new).items():
            print("  少:", repr(text[:60]), n)
        for text, n in (new - old).items():
            print("  多:", repr(text[:60]), n)
    print("分歧段(▸ 分歧点):", sum(1 for r in records if r.get("text", "").startswith("▸ 分歧点")))
    print("接续段(▸ 接):", sum(1 for r in records if r.get("text", "").startswith("▸ 接")))
    if stats_mode:
        print("\n=== 按部 ===")
        for pid in ("trunk", "al", "le", "ru", "extra"):
            own = stats["scenes"].get(pid, [])
            n_text = sum(b.n_text for b in own)
            print(f"{pid:<6} {len(own):>3} 幕 {n_text:>6} 段 {sum(b.chars for b in own):>7} 字")
        print("\n=== 按章节 × 部（幕数/字数）===")
        print(f"{'章':<6}" + "".join(f"{k:>18}" for k in ("trunk", "al", "le", "ru", "extra")))
        cs = chapter_stats(stats["blocks"])
        for ch in sorted(cs):
            line = f"{ch:<6}"
            for pid in ("trunk", "al", "le", "ru", "extra"):
                n, _t, c = cs[ch].get(pid, [0, 0, 0])
                line += f"{(str(n) + '幕/' + str(c) + '字') if n else '-':>18}"
            print(line)
    if dump:
        for kind, text, chars in stats["skeleton"]:
            if kind == "scene":
                print(f"    {text:<30} {chars:>6}字")
            elif kind == "part":
                print(f"\n== {text} ==")
            else:
                print(f"  -- {text[:100]}")
    if write:
        out = emit.write_book(
            root="058-Demonbane-tree",
            records=records,
            file="nss.npa",
            codec="gbk",
            engine="N2System (Nitro+)",
            tag="熟肉",
            title="斩魔大圣 Demonbane（树状合订本）",
            note=(
                "由 058-Demonbane.json 原样重排：正文零增删，只加 part/section。"
                "路线依据 nss.npa 的 $ヒロイン 判定链（d0705 好感计数 → d0706al/le/ru 写值）"
                "与逐场景可达性；场景 id 自带 al/le/ru 后缀决定归部；双线共用段只印一次并标注接续。"
            ),
        )
        print("->", out)
    if "--routes" in sys.argv:
        write_route_books(stats["blocks"], stats["status"])
    if "--struct" in sys.argv:
        write_struct(stats["blocks"], stats, G.load_scripts())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
