#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""031-Leyline（時計仕掛けのレイライン -黄昏時の境界線-）结构重排，正文一字不动。

原书是怎么来的
--------------
`extract_advhd.cmd_031()` 打开 `data.pac`，把 `SCRIPT.SRC` 里每个文本调用
（`17 00 01 00` + 绝对偏移）按字节序取一次 `TEXT.DAT` 的字符串，插一条 part
就落盘。所以平铺本是**一条直线**：没有幕、没有章，只有 140 条选项混在正文里。

判定依据：作品自己的场景表就在 `TEXT.DAT` 里
--------------------------------------------
`TEXT.DAT` 除台词外还存着**每一幕的场次名**，格式

    S01_01_01　初登校

即 `S{話}_{場面ブロック}_{幕}　{场次名}`。它们不被正文引用（所以 14,405 条
未被书采用），但 `TEXT.DAT` 的 id 就是文件内偏移，而 19,643 次文本调用的偏移
是**严格递增**的（实测 0 个逆序），因此每条场次名 id 就是该幕的起点：

    S01_00_00 プロローグ @1050 → 第一次文本调用 @1102 起算归属这一幕

730 条场次名去重后 = 362 幕，覆盖 S01〜S05 五章（33 / 79 / 75 / 80 / 95 幕），
与 `TEXT.DAT` 里另一条调试串 `２話[%d] ３話[%d] ４話[%d] ５話[%d]` 的五章结构吻合。
最后一条场次名 `S05_99_08` 之后，文本仍延续到 1,101,303（7,097 段 / 158,074 字），
这一段**没有任何场次名**，无法判章，故原样并作第六部并注明。

用法：`python build_leyline_tree.py`（守恒检查）`--dump` `--write` `--struct`
"""
from __future__ import annotations

import bisect
import json
import re
import sys
from collections import Counter
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import emit  # noqa: E402
import engine_pac as E  # noqa: E402
import extract_advhd as X  # noqa: E402

DATA = TOOLS.parent / "data"
RECORD = DATA / "nitro_records" / "031-Leyline.json"
BASE = Path(r"F:\Galgame\_extract\031-Leyline\時計仕掛けのレイライン-黄昏時の境界線-")

SCENE = re.compile(r"^(S\d\d)_(\d\d)_(\d\d)[\s\u3000]*(.*)$")
CHAPTER = {
    "S01": "第一部　第一話",
    "S02": "第二部　第二話",
    "S03": "第三部　第三話",
    "S04": "第四部　第四話",
    "S05": "第五部　第五話",
}
TAIL_TITLE = "第六部　場次名なしの残部（S05_99_08〔E〕以降）"


def dec(raw: bytes) -> str:
    try:
        return raw.decode("cp932")
    except UnicodeDecodeError:
        return raw.decode("cp932", "replace")


def load_source():
    arc = E.PacArchive(BASE / "data.pac")
    script = arc.read("SCRIPT.SRC")
    textdat = bytes(E.pal_decrypt(arc.read("TEXT.DAT")))
    table = X.parse_text_dat(textdat)
    calls = X.parse_script_src(script)
    return script, textdat, table, calls


def scene_table(table: dict[int, bytes]) -> list[tuple[int, str, str, str, str]]:
    """[(text_off, S, BB, ZZ, 场次名)]，按 offset 升序，同场次名只留首见。"""
    out, seen = [], set()
    for off, raw in sorted(table.items()):
        m = SCENE.match(dec(raw))
        if not m:
            continue
        key = (m.group(1), m.group(2), m.group(3))
        if key in seen:
            continue
        seen.add(key)
        out.append((off, m.group(1), m.group(2), m.group(3), m.group(4).strip()))
    return out


def build() -> tuple[list[dict], dict]:
    script, textdat, table, calls = load_source()
    scenes = scene_table(table)

    # 与平铺本逐条核对（同一个 build_pal，必须完全一致）
    rebuilt = X.build_pal(script, textdat, cn=False)
    flat = json.loads(RECORD.read_text(encoding="utf-8"))
    flat_body = [r for r in flat["records"] if r["kind"] in emit.TEXT_KINDS]
    if rebuilt != flat_body:
        for i, (a, b) in enumerate(zip(flat_body, rebuilt)):
            if a != b:
                print("首个差异", i, a, b)
                break
        raise SystemExit("重放结果与原书不一致，停止")

    ids = [s[0] for s in scenes]
    owner = [bisect.bisect_right(ids, c[0]) - 1 for c in calls]
    per = Counter(owner)
    last_off = scenes[-1][0]
    tail = [i for i in range(len(calls)) if calls[i][0] > last_off]
    tail_set = set(tail)

    groups: dict[str, list[int]] = {}
    for idx, sid in enumerate(owner):
        if idx in tail_set:
            continue
        ch = scenes[sid][1] if sid >= 0 else "S00"
        groups.setdefault(ch, []).append(idx)

    records: list[dict] = []
    skeleton: list[tuple[str, str, int, int]] = []
    part_rows: list[dict] = []

    def char_of(idxs: list[int]) -> int:
        return sum(len(rebuilt[i]["text"]) for i in idxs)

    for ch in ("S01", "S02", "S03", "S04", "S05"):
        idxs = groups.get(ch, [])
        if not idxs:
            continue
        records.append({"kind": "part", "speaker": "", "text": CHAPTER[ch]})
        n_sc = sum(1 for s in scenes if s[1] == ch)
        records.append({
            "kind": "section", "speaker": "",
            "text": f"場次名 S{ch[1:]} の {n_sc} 幕 / {len(idxs)} 段 / {char_of(idxs)} 字"
                    "（幕の区切りは TEXT.DAT の「S01_01_01　初登校」式場次名の位置）",
        })
        seen_here = set()
        for i in idxs:
            sid = owner[i]
            if sid in seen_here:
                continue
            seen_here.add(sid)
            _off, s, bb, zz, title = scenes[sid]
            block = [j for j in idxs if owner[j] == sid]
            name = title or "（場次名なし）"
            records.append({
                "kind": "section", "speaker": "",
                "text": f"▸ {s}_{bb}_{zz}　{name}（{len(block)} 段 / {char_of(block)} 字）",
            })
            for j in block:
                records.append(rebuilt[j])
            skeleton.append(("scene", f"{s}_{bb}_{zz} {name}", len(block), char_of(block)))
        part_rows.append({"part": CHAPTER[ch], "scenes": n_sc, "records": len(idxs), "chars": char_of(idxs)})
        skeleton.append(("part", CHAPTER[ch], len(idxs), char_of(idxs)))

    if tail:
        records.append({"kind": "part", "speaker": "", "text": TAIL_TITLE})
        records.append({
            "kind": "section", "speaker": "",
            "text": f"最後の場次名は {scenes[-1][1]}_{scenes[-1][2]}_{scenes[-1][3]}"
                    f"（TEXT.DAT offset {last_off}）。これ以降 {len(tail)} 段 / {char_of(tail)} 字に"
                    "場次名がいっさい無く、章の境界を作品自身のデータから決められないため分割しない。",
        })
        for i in tail:
            records.append(rebuilt[i])
        part_rows.append({"part": TAIL_TITLE, "scenes": 0, "records": len(tail), "chars": char_of(tail)})
        skeleton.append(("part", TAIL_TITLE, len(tail), char_of(tail)))

    stats = {
        "scenes": len(scenes), "calls": len(calls), "parts": part_rows,
        "skeleton": skeleton, "records": records,
        "chapters": {ch: sum(1 for s in scenes if s[1] == ch) for ch in CHAPTER},
        "tail": len(tail), "last_scene": list(scenes[-1]),
        "empty_scenes": [f"{s[1]}_{s[2]}_{s[3]}" for i, s in enumerate(scenes) if per[i] == 0],
    }
    return records, stats


def main() -> int:
    records, stats = build()
    body = [r for r in records if r.get("kind") in emit.TEXT_KINDS]
    st = emit.stats(body)
    flat = json.loads(RECORD.read_text(encoding="utf-8"))
    print(f"原书  {flat['stats']['records']} 段 / {flat['stats']['chars']} 字")
    print(f"新书  {st['records']} 段 / {st['chars']} 字   差 {st['chars'] - flat['stats']['chars']:+d} 字")
    print(f"part {sum(1 for r in records if r['kind'] == 'part')} 条，"
          f"section {sum(1 for r in records if r['kind'] == 'section')} 条")
    print("场次名（幕）:", stats["scenes"], "各章幕数:", stats["chapters"])
    print("末尾无名部分:", stats["tail"], "段；最后场次名:", stats["last_scene"])
    print("0 段幕:", stats["empty_scenes"] or "无")
    for row in stats["parts"]:
        print(f"  {row['part'][:34]:<36}{row['records']:>7} 段 {row['chars']:>8} 字")
    new = Counter((r["kind"], r["speaker"], r["text"]) for r in body)
    old = Counter((r["kind"], r["speaker"], r["text"]) for r in flat["records"] if r["kind"] in emit.TEXT_KINDS)
    print("正文多重集一致（含说话人）:", new == old)
    if new != old:
        for t, n in (old - new).items():
            print("  少:", t[2][:40], n)
        for t, n in (new - old).items():
            print("  多:", t[2][:40], n)
    print("选项 原/新:", flat["stats"]["choice"], st["choice"])
    if "--dump" in sys.argv:
        for kind, text, n_seg, n_chr in stats["skeleton"]:
            if kind == "part":
                print(f"\n== {text} ==   {n_seg} 段 / {n_chr} 字")
            else:
                print(f"     {text[:64]:<66}{n_seg:>5} 段 {n_chr:>7} 字")
    if "--struct" in sys.argv:
        out = DATA / "engine_trials" / "struct_rest.json"
        payload = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
        payload["leyline"] = {
            "slug": "struct_leyline",
            "root": "031-Leyline",
            "engine": "SoftPal/Pal（PAC + SCRIPT.SRC + TEXT.DAT）",
            "source": str(BASE / "data.pac"),
            "method": (
                "TEXT.DAT 内に場次名 S{話}_{ブロック}_{幕}　{場次名} が 730 条（同値重複を除き 362 幕）"
                "格納されており、本文からは参照されない。TEXT.DAT の id はファイル絶対偏移で、"
                "19,643 回のテキスト呼び出しの偏移は厳密に昇順（逆転 0）。したがって各場次名の id が"
                "その幕の開始位置になり、呼び出しを場次名で区切ると幕分割が一意に決まる。"
            ),
            "counts": {
                "scenes": stats["scenes"], "chapters": stats["chapters"],
                "tail_records": stats["tail"],
                "parts": [{k: v for k, v in row.items()} for row in stats["parts"]],
            },
            "last_anchor": {"offset": stats["last_scene"][0],
                            "scene": "_".join(stats["last_scene"][1:4]),
                            "title": stats["last_scene"][4]},
            "empty_scenes": stats["empty_scenes"],
            "verification": {
                "flat_records": flat["stats"]["records"], "tree_records": st["records"],
                "flat_chars": flat["stats"]["chars"], "tree_chars": st["chars"],
                "char_delta": st["chars"] - flat["stats"]["chars"],
                "multiset_equal": new == old,
                "replay_equals_flat": True,
            },
            "doubts": [
                "S05_99_08（offset 704,910）以降の 7,097 段 / 158,074 字には場次名が無い。"
                "内容的には第五話の続きと個別ルート（眠子・鍔姫）を含むが、章境界の根拠が"
                "作品データに無いため分割せず第六部に一括した。",
                "章名は「第一話」〜「第五話」しか無い（TEXT.DAT のデバッグ串"
                "「２話[%d] ３話[%d] ４話[%d] ５話[%d]」で五章構成を確認）。各話の副題は存在しない。",
                "場次名の第2要素（S01_**01**_01 の中央）は場面ブロック番号で、話の中の区切り。"
                "第3要素は幕番号。ブロックを節として使うかは口径の問題で、本樹は幕単位で節にした。",
                "0 段の幕（場次名だけで本文が無い）は " + str(len(stats["empty_scenes"])) + " 件。節を作らず飛ばした。",
                "選択肢 140 条は SCRIPT.SRC の `17 00 01 00 | off | 02 00 | 06 00` ブロック。"
                "平铺本ではそのまま本文の間に並んでいる（前後の幕に归属）ので、本樹も動かしていない。",
                "タイトル画面・システム画面の文字列は場次名の外にあり、平铺本に入っていない（増補していない）。",
            ],
        }
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        print("  ->", out)
    if "--write" in sys.argv:
        out = emit.write_book(
            root="031-Leyline-tree",
            records=records,
            file="data.pac!SCRIPT.SRC+TEXT.DAT",
            codec="cp932",
            engine="softpal",
            tag="生肉",
            title="時計仕掛けのレイライン 黄昏時の境界線（结构重排本）",
            note=(
                "由 031-Leyline.json 原样重排：正文零增删，只加 part/section。"
                "幕的划分取 TEXT.DAT 内嵌的场次名（S01_01_01　初登校…）的偏移位置，"
                "即作品自己的场景表；五章结构另由 TEXT.DAT 的调试串佐证。"
                "末段 7,097 段无场次名，未分割。"
            ),
        )
        print("->", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
