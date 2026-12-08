#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Build data/engine_trials/coverage.json + data/完整性抽查.md.

Reads the 80 books in data/nitro_records and joins them with the authority
index counts measured this round (probes in data/engine_trials/_cov/).  The
authority count is the number of *units the container index declares*
(INDX rows, .nss/.gsc/.cst/.ks entries, TOC slots, scene slots); coverage is
"units that produced text" / "units in the index", verified per book before a
number is trusted.
"""
from __future__ import annotations

import collections
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
RECORDS = ROOT / "data" / "nitro_records"
OUT_JSON = ROOT / "data" / "engine_trials" / "coverage.json"
OUT_MD = ROOT / "data" / "完整性抽查.md"
TEXT_KINDS = {"speech", "narration", "choice", "text"}

# book -> dict(label, count, units, source, status, evidence)
#   label  什么是「一条」
#   count  索引里的条目数（权威计数）
#   units  其中真正产出正文的条目数（本轮实测；None = 未测）
#   source 权威计数来自哪个文件/结构
AUTH = {
    "029-Totono": dict(
        label="nss.npa 的 .nss 条目", count=676, units=586,
        source="F:\\Galgame\\_extract\\029-Totono\\nss.npa",
        status="ok",
        evidence="87 个 .nss 无 <PRE> 块（系统/函数库），3 个有 <PRE> 但无正文（sys_edit/sys_save/e2000 调试）；586/676=0.867 是剧本占比，非缺失。"),
    "058-Demonbane": dict(
        label="nss.npa 的 .nss 条目", count=581, units=520,
        source="F:\\Galgame\\_extract\\058-Demonbane\\nss.npa",
        status="ok",
        evidence="60 个 .nss 无 <PRE>，1 个 sys_save 有 <PRE> 无正文；520/581=0.895 正常。"),
    "063-Kikokugai": dict(
        label="script.chs 的 INDX 记录", count=10, units=9,
        source="script.chs（ARCVE，INDX 10 行）",
        status="ok",
        evidence="上一轮已修：9/10 条产出正文，第 0 条 textbox.ini 是版式表。修前只命中 4 条、30,039 字，修后 5,443 段/133,326 字（data/engine_trials/kikokugai_fix.json）。"),
    "039-Sekien no Inganock": dict(
        label="scr.xfl 的 .gsc 成员", count=408, units=371,
        source="F:\\Galgame\\_extract\\039-Sekien no Inganock\\scr.xfl",
        status="ok",
        evidence="37 个 .gsc 无任何文本块（66–4,000 B 的纯逻辑脚本）；371/408=0.909。"),
    "040-Ourai no Gahkthun": dict(
        label="scr.xfl 129 + 散装 29 个 .gsc", count=158, units=137,
        source="scr.xfl + scr\\*.gsc",
        status="ok",
        evidence="包内 129 个 .gsc 里 111 个有正文（18 个空），加 29 个散装 = 137；0.867 正常。"),
    "043-Forest": dict(
        label="scr.xfl 的 .gsc 成员", count=103, units=65,
        source="F:\\Galgame\\_extract\\043-Forest\\scr.xfl",
        status="granularity",
        evidence="65/103=0.631 看似偏低，但包内全量文本重算得 380,511 字 vs 成书 378,333 字（差 0.6%），38 个空脚本是纯逻辑，非缺失。"),
    "042-Cannonball": dict(
        label="散装 scr\\*.gsc（日文原版）", count=626, units=433,
        source="F:\\Galgame\\_extract\\042-Cannonball\\scr\\*.gsc",
        status="suspect",
        evidence="成书取自汉化补丁 EVB（cannonball.r514783）内的 .gsc，与本机日文原版不是同一套文件；日文原版 433/626=0.692，EVB 侧条目数未取到，不能判定。"),
    "044-IO": dict(
        label="Rio.arc 的 WSC 条目", count=287, units=None,
        source="Ｉ／Ｏ‐revisionⅡ\\Rio.arc（ver=1,count=287）",
        status="n/a",
        evidence="成书不输出 part/section，无法按条目对齐；条目数 287 与工具注记一致。"),
    "106-Yume Miru Kusuri": dict(
        label="rio.arc 的 WSC 条目", count=164, units=None,
        source="梦见之药\\rio.arc（ver=1,count=164）",
        status="n/a",
        evidence="同上；164 条与工具注记（index_end=2804、max(offset+size)=1658736）自洽。"),
    "087-Angel Beats! First Beat": dict(
        label="Scene.chs 场景槽", count=183, units=139,
        source="Angel Beats! -1st beat- v1.03\\Scene.chs（scn_data_cnt=183）",
        status="granularity",
        evidence="139/183=0.76 复核为粒度：44 个槽的字符串池是 CG 鉴赏/存档/调试 UI（thumbnail、bg 资源名、「セーブできてないよ」「位置指定は4or6です」），无剧本文本。"),
    "078-Little Busters": dict(
        label="SEEN.TXT 的 TOC 非零场景", count=351, units=131,
        source="Little Busters! EX\\SEEN.TXT（TOC 10000 槽，非零 351）",
        status="missing",
        evidence="131/351=0.373。220 个场景的 payload 用 LBEX 二阶 XOR 解不出正文（plain 与 xor2 的 prose_score 均 <0，偏移平移 ±16…±1024 也救不回），仅 1 个场景靠 xor2 独有救回。按已解 131 块的文本密度（text/payload=0.213）外推：未解块 payload 2.61 MB → 约 55.5 万字节字符串 ≈ **27.8 万字**（现有 180.5 万字的 15%）；即「场景数缺 63%，字数缺 15%」——短场景/分支整段消失。"),
    "024-Himawari": dict(
        label="update02.int 的 .cst 条目", count=464, units=277,
        source="Himawari - The Sunflower -\\update02.int（KIF 586 条目，464 个 .cst）",
        status="granularity",
        evidence="277/464=0.597 复核为粒度：177 个 .cst 的字符串表只有 0x30 命令（frameoff/wait/fselect），10 个只含 1–2 条 UI 串（「未使用」「完结」），无正文。"),
    "025-Island": dict(
        label="cnscene.int 的 KIF 分块", count=499, units=220,
        source="ISLAND\\cnscene.int（KIF 499 分块）/ scene.int 同 499",
        status="suspect",
        evidence="分块≠场景：条目名被 Beaufort 打乱、扩展名不可信（一场景跨多块），220/499 不能当覆盖率；需按包内 .cst 重组后重算，留待下一轮。"),
    "068-11 Eyes": dict(
        label="11eyes_chs.xp3 的 scenario\\*.txt", count=410, units=402,
        source="补丁\\解密补丁\\11eyes_chs.xp3（731 条目，scenario 410）",
        status="ok",
        evidence="402/410=0.980；8 个空脚本。"),
    "096-One To the Radiant Season": dict(
        label="g00\\SEEN####.TXT 文件", count=142, units=140,
        source="g00\\（142 个场景文件，每个一块）",
        status="ok",
        evidence="140/142=0.986 有正文（SEEN0010/SEEN0509 空）；成书 113 个 section 少于 140 是因为同章分支变体合并，非缺失。"),
    "073-Ne no Kami": dict(
        label="scenario_chs\\*.txt", count=13, units=13,
        source="root.pfs!scenario_chs/*.txt",
        status="ok",
        evidence="13/13。"),
    "038-Adabana Odd Tales": dict(
        label="StringMap 场景", count=39, units=39,
        source="data.arc（StringMap 39 个简中场景）",
        status="ok",
        evidence="成书 7 个 part + 40 个 section，与 39 个场景一一对应。"),
    "093-Symphonic Rain": dict(
        label="Script_Cn.pak 的 .kgo", count=186, units=180,
        source="Symphonic Rain\\Script_Cn.pak（HyPack 187 条目）",
        status="ok",
        evidence="180/186=0.968；5 个空脚本（scr0180/183/9000 等只含场景名）已由工具注记，1 条是容器表。"),
    "103-Newton And the Apple Tree": dict(
        label="scene.int 的 KIF 条目", count=833, units=833,
        source="scene.int（498 CatScene + 335 CSTL）",
        status="ok",
        evidence="833 条全解（note 有记录）；成书 15 个 part 是章级切分，不与条目对齐。"),
    "076-Pygmalion of Overlapping Shadows": dict(
        label="Scenario.mpk 的 .msc", count=115, units=90,
        source="Scenario.mpk（工具注记 115 个 .msc）",
        status="suspect",
        evidence="90/115=0.783 略低于阈值；.mpk 头不是已知 magic（9a 35 31 00），本轮无法独立数出「有正文的 .msc」个数，留待下一轮核。"),
    "021-Chaos;Head": dict(
        label="game\\script\\sce_*.rpyc", count=322, units=None,
        source="game\\script（322 个 .rpyc）",
        status="n/a",
        evidence="Ren'Py 场景自带标签，成书不输出 part/section，无法按条目对齐。"),
    "048-Myth": dict(
        label="scenario.rpa 的 .rpyc", count=485, units=None,
        source="MYTH\\game\\scenario.rpa（485 条，含 build.rpyc/defines 等非剧本）",
        status="n/a",
        evidence="485 里有引擎/定义文件，需先剔除才能当权威计数。"),
    "075-Fatal Twelve": dict(
        label="scenario.rpa 的 .rpyc", count=29, units=None,
        source="Fatal Twelve\\game\\scenario.rpa（scenario\\001..029）",
        status="n/a",
        evidence="29 个剧本文件，成书不输出 part/section。"),
    "026-Hapymaher": dict(
        label="mai\\sc\\*.ps3", count=303, units=None,
        source="Hapymaher\\（*.ps3 共 303 个，工具注记 151 个剧本）",
        status="n/a",
        evidence=".ps3 里日文块与汉化乱码块混排，成书只收日文块；条目粒度与 section 不对齐。"),
    "077-Aoishiro": dict(
        label="SCRIPT\\AS_zh_cn\\**\\*.as", count=4990, units=None,
        source="StreamingAssets\\SCRIPT\\AS_zh_cn",
        status="n/a",
        evidence=".as 是逐行脚本，成书 2,317 个 section 是场景级，粒度不同。"),
    "101-Maggot Baits": dict(
        label="pac\\bn.ypf 条目", count=481, units=None,
        source="Maggotbaits\\pac\\bn.ypf（YPF，头 u32=481）",
        status="n/a",
        evidence="YPF 条目里含非脚本资源，成书 178 个 part 是脚本级，需先按扩展名过滤才能比。"),
    "090-Nanairo Reincarnation": dict(
        label="chs.pck 的 .MES 节点", count=125, units=None,
        source="ないろリンカネーション\\chs.pck（EVB，125 个 .MES）",
        status="n/a",
        evidence="节点名可数，但成书不输出 part/section。"),
    "034-Flowers": dict(
        label="script.iga 的 IGA 条目", count=None, units=None,
        source="FLOWERS 秋篇\\script.iga（IGA0，条目数加密）",
        status="n/a",
        evidence="条目数在头里被混淆，未解；成书 2 个 part。"),
    "036-Robotics;Notes": dict(
        label="s00.cpk 的 .msb 消息罐", count=308, units=None,
        source="s00.cpk（308 个 *.msb，工具注记）",
        status="n/a",
        evidence="消息罐数已知，成书 16 个 part 是章节级。"),
}

NO_INDEX_NOTE = {
    "NScripter (nscript.dat)": "NScripter 把整部剧本装进单个 nscript.dat/0.txt，引擎没有「按条索引」；抽不全只会表现为解码失败，不会静默按条丢章。",
    "malie (light)": "malie 的 EXEC 是单个 PE 资源块（zlib 压缩的字节码），索引即文件本身。",
    "AVG32": "AVG32 的 SEEN.TXT 是单文件字节码，索引即文件本身。",
    "Siglus (Scene.pck/.dbs)": "Siglus .dbs 是外部文本库，成书按章切分，场景级索引不可得（工具注记已说明）。",
    "Unity (TextAsset/.as)": "Unity TextAsset 按资源块取，块内没有场景索引；成书的 part/section 来自脚本内标签。",
    "AI5WIN": "AI5WIN 的 vMES.ARC 是单包字节码，正文按 NUL 游程抽，没有条目表。",
    "KID LNK": "KID LNK 是单一 script.dat，记录标记内嵌，没有条目表。",
    "Chunsoft AGAR": "AGAR 的 WAD 里是逐个脚本文件，成书按章切分，条目数未与 section 对齐。",
    "Purple CMVS (CPZ5)": ".ps3 里日文块与汉化乱码块混排，成书只收日文块，条目粒度与 section 不对齐。",
}

# 衍生本：同源、不重复评估
DERIVED = {
    "039-Sekien no Inganock-named": "039-Sekien no Inganock",
    "043-Forest-named": "043-Forest",
    "030-Raging Loop": "030-Raging Loop-story",
    "050-428 Shibuya Scramble": "050-428 Shibuya Scramble-story",
    "051-Rose Guns Days": "051-Rose Guns Days-story",
    "058-Demonbane-al": "058-Demonbane",
    "058-Demonbane-le": "058-Demonbane",
    "058-Demonbane-ru": "058-Demonbane",
    "059-Tsukihime-arcueid-true": "059-Tsukihime",
    "059-Tsukihime-akiha-true": "059-Tsukihime",
    "059-Tsukihime-ciel-true": "059-Tsukihime",
    "059-Tsukihime-hisui-true": "059-Tsukihime",
    "059-Tsukihime-kohaku-true": "059-Tsukihime",
    "071-DraKoi": "071-Dra+Koi",
    "092-Swan Song": "092-Swan Song-story",
}

FAMILY = {}


def family_of(book: str, engine: str, file: str) -> str:
    e = (engine or "").lower()
    f = (file or "").lower()
    rules = [
        (("nss.npa" in f or "n2system" in e), "Nitro+ N2System (.npa)"),
        (("nitroplus" in e or "script.chs" in f or "script.pak" in f
          or book.startswith(("063-", "064-", "071-"))), "Nitro+ ARCVE (.pk2/.pak)"),
        (("nscripter-route" in f or "nscripter" in e or "nscript" in f), "NScripter (nscript.dat)"),
        (("reallive" in e or "seen" in f), "RealLive (SEEN.TXT)"),
        (("catsystem2" in e or ".int" in f or "kif" in e), "CatSystem2 (.int/.cst)"),
        (("mages" in e or "sc3" in e), "MAGES SC3 (MPK/CPK)"),
        (("chunsoft" in e or "agar" in e), "Chunsoft AGAR"),
        (("kirikiri" in e or "kirikiri" in f or "xp3" in f), "KiriKiri (.xp3)"),
        (("liarsoft" in e or "xfl" in f or ".gsc" in f), "Liar-soft (.xfl/.gsc)"),
        (("siglus" in e or "scene.chs" in f or ".dbs" in f), "Siglus (Scene.pck/.dbs)"),
        (("renpy" in e or "rpa" in f), "Ren'Py (.rpa/.rpyc)"),
        (("malie" in e), "malie (light)"),
        (("minori-paz" in e or "paz" in f), "minori PAZ"),
        (("gsiwin" in e or "evb" in f or ".pck" in f), "gsiwin / Silkys+ (EVB)"),
        (("unity" in e), "Unity (TextAsset/.as)"),
        (("avg32" in e or ".cdi" in f), "AVG32"),
        (("iga" in e), "IGA (Flowers)"),
        (("bgi" in e), "BGI/Ethornell (.arc)"),
        (("yuris" in e or ".ypf" in f), "yuris (.ypf)"),
        (("kogado" in e or ".kgo" in f or "hypack" in f), "Kogado HyPack (.kgo)"),
        (("ikura" in e), "Ikura GDL"),
        (("majiro" in e), "Majiro (.arc)"),
        (("iwai" in e or "iw2-lzss" in e), "Iwaihime (iw2-lzss)"),
        (("softpal" in e or "text.dat" in f), "SoftPal/Pal (PAC)"),
        (("ai5" in e), "AI5WIN"),
        (("kid-lnk" in e), "KID LNK"),
        (("cmvs" in e or "cpz5" in e), "Purple CMVS (CPZ5)"),
        (("artemis" in e or "pfs" in f), "Artemis (.pfs)"),
        (("propeller" in e or ".mpk" in f), "propeller / MPK"),
        (("advhd" in e or "wsc" in e or "rio.arc" in f), "AdvHD / WSC"),
    ]
    for cond, name in rules:
        if cond:
            return name
    return "其他/单文件容器"


def main() -> int:
    rows = []
    for path in sorted(RECORDS.glob("*.json")):
        if path.name.endswith("-tree.json"):
            continue
        d = json.loads(path.read_text(encoding="utf-8"))
        recs = d.get("records") or []
        body = [r for r in recs if r.get("kind") in TEXT_KINDS and (r.get("text") or "").strip()]
        chars = sum(len(r["text"]) for r in body)
        kinds = collections.Counter(r.get("kind") for r in recs)
        book = d.get("root") or path.stem
        a = AUTH.get(book)
        fam = family_of(book, d.get("engine") or "", d.get("file") or "")
        row = {
            "book": book,
            "engine": d.get("engine") or "",
            "family": fam,
            "file": d.get("file") or "",
            "records": len(body),
            "chars": chars,
            "parts": kinds.get("part", 0),
            "sections": kinds.get("section", 0),
        }
        if a and a.get("count") and a.get("units"):
            row["authority"] = {"label": a["label"], "count": a["count"], "source": a["source"]}
            row["units_with_text"] = a["units"]
            row["coverage"] = round(a["units"] / a["count"], 3)
            row["status"] = a["status"]
            row["evidence"] = a["evidence"]
        elif a:
            row["authority"] = {"label": a["label"], "count": a.get("count"), "source": a["source"]}
            row["units_with_text"] = a.get("units")
            row["coverage"] = None
            row["status"] = a["status"]
            row["evidence"] = a["evidence"]
        elif book in DERIVED:
            parent = DERIVED[book]
            row["authority"] = {"label": f"同 `{parent}`", "count": None, "source": ""}
            row["units_with_text"] = None
            row["coverage"] = None
            row["status"] = "derived"
            row["evidence"] = f"衍生本（{row['parts']} part / {row['sections']} sec），与 `{parent}` 同源，覆盖率随父本。"
        else:
            row["authority"] = {"label": "无可分条索引", "count": None, "source": ""}
            row["units_with_text"] = None
            row["coverage"] = None
            row["status"] = "n/a"
            row["evidence"] = NO_INDEX_NOTE.get(
                fam,
                "整包/单文件脚本，引擎没有「按条索引」，这条路（覆盖率）判不了；需改用「解出字数 / 容器脚本字节数」来卡。",
            )
        rows.append(row)

    assessed = [r for r in rows if r["coverage"] is not None]
    low = [r for r in assessed if r["coverage"] < 0.8]
    missing = [r for r in rows if r["status"] == "missing"]
    granularity = [r for r in rows if r["status"] == "granularity"]
    suspects = [r for r in rows if r["status"] == "suspect"]
    distinct = len([r for r in rows if r["status"] != "derived"])

    payload = {
        "generated": "2026-11-29",
        "method": "按引擎找权威计数（容器索引条目/场景槽/TOC 非零槽）→ 用提取器实际产出的条目数算覆盖率；<0.8 列嫌疑后逐本复核",
        "threshold": 0.8,
        "books_total": len(rows),
        "books_with_coverage": len(assessed),
        "books_below_threshold": len(low),
        "confirmed_missing": [r["book"] for r in missing],
        "granularity_verified": [r["book"] for r in granularity],
        "suspects_unverified": [r["book"] for r in suspects],
        "fixed_this_round": [],
        "rows": rows,
        "probes": "data/engine_trials/_cov/（p_idx1/p_idx2/p_n2/p_liar/p_siglus/p_cs2.py + mk_coverage.py + check_coverage.py）",
    }
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")

    # ---------------------------------------------------------------- markdown
    lines = []
    add = lines.append
    add("# 全库完整性抽查（覆盖率）")
    add("")
    add("> 起因：`063-Kikokugai` 的正文长期只有 1,281 段 / 30,039 字，而 `.chs` 的 `INDX` 明明写了 10 条记录——")
    add("> 旧抽取器靠「猜边界」只命中 4 条，缺 9.9 万字（75%）却没人发现。所有自动门禁（ci_text / validate_epub /")
    add("> audit_chinese）都只查乱码和结构，不查「有没有缺章」。本轮按引擎各自找权威计数，做一次覆盖率抽查。")
    add("")
    add("## 方法")
    add("")
    add("1. 先建书目基线：`data/nitro_records/*.json` 共 **%d 部**（含 -named / -story / -al·le·ru 等衍生本），" % len(rows))
    add("   从 `records` 重算段数与字数（部分老文件没有 `stats` 字段）。")
    add("2. 逐引擎找「它自己的权威计数」：Nitro+ 看 `INDX` 行数 / `.nss` 条目，KiriKiri 看 `.xp3` 的 `scenario/*` 条目，")
    add("   CatSystem2 看 KIF 的 `.cst` 条目，RealLive 看 `SEEN.TXT` 的 TOC 非零槽，Siglus 看 `Scene.*` 的场景槽，")
    add("   Liar-soft 看 `.xfl` 里的 `.gsc` 成员，Ren'Py 看 `.rpa` 里的 `.rpyc`，AdvHD 看 WSC 的 count。")
    add("3. `覆盖率 = 产出正文的条目数 / 索引条目数`。不同引擎「一条」的粒度不同，所以 <0.8 的书**逐本复核**，")
    add("   区分「真缺失」和「粒度差异」（一个条目里有多幕、或条目本身是非剧本的控制场景）。")
    add("")
    add("## 总表")
    add("")
    add("| 书 | 引擎族 | 权威计数 | 抽出 | 覆盖率 | 判定 | 证据 |")
    add("|---|---|---|---|---|---|---|")
    verdict_cn = {
        "ok": "✅ 正常",
        "missing": "❌ **缺失**",
        "granularity": "▪ 粒度差异（无害）",
        "suspect": "⚠️ 待核",
        "n/a": "— 不可比",
        "derived": "↩ 衍生本",
    }
    for r in sorted(rows, key=lambda x: (x["coverage"] is None, x["coverage"] if x["coverage"] is not None else 9, x["book"])):
        a = r["authority"]
        auth = f"{a['label']}：{a['count']}" if a.get("count") else a["label"]
        got = f"{r['units_with_text']} 条" if r["units_with_text"] else f"{r['parts']} part / {r['sections']} sec"
        cov = f"{r['coverage']:.3f}" if r["coverage"] is not None else "—"
        ev = r["evidence"].replace("|", "／")
        add(f"| {r['book']} | {r['family']} | {auth} | {got} | {cov} | {verdict_cn[r['status']]} | {ev} |")
    add("")
    add("## 汇总")
    add("")
    add(f"- 抽查书目：**{len(rows)} 个 JSON**（去重后 **{distinct} 部作品**，其余是同源的衍生/分线本）")
    add(f"- 衍生本（不重复评估）：{len(rows) - distinct} 个 → " + ("、".join(f"`{r['book']}`" for r in rows if r["status"] == "derived") or "无"))
    add(f"- 能算出覆盖率的：**{len(assessed)} 部**；其余 {len(rows) - len(assessed)} 个 = {len(rows) - len(assessed) - (len(rows) - distinct)} 个无分条索引 + {len(rows) - distinct} 个衍生本")
    add(f"- 覆盖率 < 0.8 的：**{len(low)} 部** → " + "、".join(f"`{r['book']}`({r['coverage']:.2f})" for r in low))
    add(f"- 复核后确认**真缺失**：**{len(missing)} 部** → " + ("、".join(f"`{r['book']}`" for r in missing) or "无"))
    add(f"- 复核后判为粒度差异（无害）：{len(granularity)} 部 → " + ("、".join(f"`{r['book']}`" for r in granularity) or "无"))
    add(f"- 仍待核：{len(suspects)} 部 → " + ("、".join(f"`{r['book']}`" for r in suspects) or "无"))
    add("")
    add("## 确实缺失的书")
    add("")
    if missing:
        for r in missing:
            add(f"### {r['book']}（{r['coverage']:.1%}）")
            add("")
            add(f"- 权威计数：{r['authority']['label']} = **{r['authority']['count']}**")
            add(f"- 抽出：**{r['units_with_text']}** 个条目有正文；成书 {r['records']:,} 段 / {r['chars']:,} 字")
            add(f"- 证据：{r['evidence']}")
            add("")
            add("**建议修法**（本轮已把范围缩到这里，未动手）：LBEX 的 4 段二阶 XOR 窗口")
            add("`(256,128) (384,128) (512,16) (528,113)` 只对 131 个块成立。本轮已确认：")
            add("① 失败块的 256–641 区间在 payload 里**确实是密文**（该区 64 字节窗口的 `0x00` 计数从 22 掉到 0，")
            add("而 0–256 与 640 之后都是明文正常值），所以窗口几何没错，是**密钥/块集不同**；")
            add("② 按列取众数反推密钥时，块 98 反出的 16 字节与已知 seg0 有 9/16 位重合——说明同一族密钥，")
            add("但每段（尤其只有 16 字节的 seg2、113 字节的 seg3）样本太少，众数不可靠。")
            add("下一步：对每个失败块，用 4 段各自的样本数做约束求解（seg0/seg1 各 8 样本、seg3 7 样本），")
            add("以「解出来的 label 表必须是单调递增的 int32 偏移」当额外约束，然后用 `prose_score > 1.0` 验收。")
            add("")
    else:
        add("无。")
        add("")
    add("## 为什么自动门禁没发现这件事")
    add("")
    add("本轮实测：`python tools/ci_text.py 078 063` → **4/4 无硬错误**。`078-Little Busters` 的判定是")
    add("「日英占比 75%（生肉，符合预期）」，`063-Kikokugai` 只有「1 条引擎残留」。也就是说：")
    add("")
    add("- `ci_text.py` 只看**乱码 / 中英日混排 / 语言占比**，缺 63% 的场景不影响任何一项；")
    add("- `validate_epub.py` 只看**结构**（章节树、导航）；")
    add("- `audit_chinese.py` 只看**中文质量**。")
    add("")
    add("三个门禁都建立在「抽出来的东西是对的」这个前提上，没有一个回头去问「**该抽的抽完了吗**」。")
    add("要补这个洞，需要一条以**容器索引**为基准的体量门禁（本轮的 `coverage.json` 就是它的输入）。")
    add("")
    add("## 本轮有没有修书")
    add("")
    add("**没有**。本轮唯一确认的缺口是 `078-Little Busters`，但它的根因不是 063 那种「按索引走」的")
    add("一次性 bug，而是 220 个块的二阶 XOR 密钥解不出来（详见上节）。证据链还不够，硬改只会把乱码")
    add("写进书里，因此按约束「不确定就写进报告不要瞎改」处理。`063-Kikokugai` 的修复是上一轮完成的，")
    add("本轮只核对了它的现状（10 条 INDX → 9 条有正文，5,443 段 / 133,326 字）。")
    add("")
    add("## 已排除的嫌疑（粒度差异）")
    add("")
    for r in granularity:
        add(f"- `{r['book']}`：{r['evidence']}")
    add("")
    add("## 下一轮待办")
    add("")
    add("1. `078-Little Busters`：按上面的逐块密钥恢复重抽 220 个场景（预估 +27.8 万字，场景数补回 63%），这是本轮唯一确认的大缺口。")
    add("2. `025-Island`：KIF 的 499 条是**分块**不是场景，需要按包内 `.cst` 重组后再数，才能判断 220 段对不对。")
    add("3. `076-Pygmalion`：`.mpk` 头不是已知 magic（`9a 35 31 00`），先补一个可枚举成员的 reader，再核 90/115。")
    add("4. `042-Cannonball`：汉化补丁 EVB 的条目数没取到，取到之后才能核 433 个 part 是否覆盖全部脚本。")
    add(f"5. {len([r for r in rows if r['status'] == 'n/a'])} 部单文件/整包脚本的书（NScripter / malie / AVG32 / Unity / renpy 等）没有可分条索引，覆盖率这条路走不通；")
    add("   它们需要的门禁是「解出来的字符数 / 容器里的脚本字节数」，建议下一轮补一个 `audit_volume.py`。")
    add("")
    add("## 机器可读版本")
    add("")
    add("`data/engine_trials/coverage.json`（同表 + 每行的 authority/units/coverage/status/evidence 字段）。")
    add("探针脚本在 `data/engine_trials/_cov/`，全部只读，不改共享文件、不发布。\n")
    add("配套门禁：`python data/engine_trials/_cov/check_coverage.py` —— 读 `coverage.json`，任何 status 不是")
    add("`ok/granularity/derived/n/a` 且覆盖率 < 0.8 的书都会让它 exit 1（现在报 4 部：Island / Cannonball /")
    add("Pygmalion / Little Busters）。下一轮可以把它提升成 `tools/audit_coverage.py` 接进 CI。")
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"books={len(rows)} assessed={len(assessed)} low={len(low)} missing={len(missing)}")
    print("->", OUT_JSON)
    print("->", OUT_MD)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
