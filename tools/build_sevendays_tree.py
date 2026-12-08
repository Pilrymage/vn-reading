#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Rebuild `095-Seven Days` as 章（ルート）→ 日（場景）— no text touched.

The flat book is `kirikiri:merged`: the 36 `scenario/*.ks` of `data.xp3`
concatenated in **path order**, i.e. `00-プロローグ`, `00-プロローグ２` …,
`01-サクラ`, `01-サクラ特典なし`, `01-サクラ２`, … `08-ゼロ`, then the shared
battle scripts.  That order is alphabetical, not narrative, and nothing in the
book says where one day ends.

The game declares its own map twice, and both agree:

    ;■イベント名：01-サクラ                     the file's own chapter name
    *お着替え完了|７月２０日　サクラ１日目          scene-select label = day banner
    *サクラ２|７月２１日　サクラ２日目
    *紫戦スタート|魔法使いマリー　紫戦            a battle sub-scene banner
    [call storage=紫戦.ks target=*戦闘]          and here is where it runs

So the tree is

    part     = 章   route: プロローグ / サクラ / コトハ / マリ / イチル /
                   シズク / ネネ / 千夜子 / 零   (+ 附録: shared battle scripts)
    section  = 日   `*label|７月２０日　サクラ１日目` — the story is one week
                    per heroine, the weeks running 7/20 … 9/1 back to back

Two things are *reordered*, and only these:

    * `00-プロローグ７` is a 7/20 Sakura-day-1 scene parked in the prologue
      block; it stays where the archive put it (its banner says so).
    * the six `魔法使いマリー` battle scripts live at the end of the archive but
      are `[call]`ed from inside `03-マリ`; each one is inserted at its call
      site so the battle is read where it happens.  `戦闘.ks` / `戦闘2.ks` are
      the shared battle UI library called ~20 times per battle — they stay in
      the appendix rather than being duplicated.
    * the `特典なし` scripts are the bonus-less variant of a route opening
      (called from the main file when the bonus scene is absent); each one is
      placed at the end of its route under a `※` heading.

`build_sevendays_marks.walk()` mirrors `engine_kirikiri_ks.parse_ks` line for
line and is asserted record-identical per file, so slicing the flat book is
exact rather than heuristic: the slices, put back in path order, must equal the
flat body before anything is written.

Output: data/nitro_records/095-Seven Days-tree.json  (new file; the flat
original stays untouched.)
"""
from __future__ import annotations

import collections
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_kirikiri_ks as K  # noqa: E402
from build_sevendays_marks import is_day, walk  # noqa: E402
import build_sevendays_probe as P  # noqa: E402
from build_sevendays_probe import story_scripts  # noqa: E402
from emit import TEXT_KINDS, write_book  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
ORIG = DATA / "nitro_records" / "095-Seven Days.json"
ROOT = "095-Seven Days-tree"
MIN_SEG = 8  # a heading over fewer than this many records is merged forward

S = "scenario/"
P1 = S + "00-プロローグ"
PARTS: list[tuple[str, list[str]]] = [
    (
        "第一部　プロローグ（共通序章・７月１９日〜２１日）",
        [P1 + ".ks"] + [f"{P1}{k}.ks" for k in "２３４５６７"],
    ),
    ("第二部　サクラ（７月２０日〜２６日）", [S + "01-サクラ.ks", S + "01-サクラ２.ks"]),
    ("第三部　コトハ（７月２７日〜８月２日）", [S + "02-コトハ.ks"]),
    ("第四部　マリ（８月３日〜９日）", [S + "03-マリ.ks", S + "03-マリ２.ks"]),
    ("第五部　イチル（８月１０日〜１６日）", [S + "04-イチル.ks"]),
    ("第六部　シズク（８月１７日〜２３日）", [S + "05-シズク.ks"]),
    ("第七部　ネネ（８月２４日〜３０日）", [S + "06-ネネ.ks"]),
    ("第八部　千夜子（８月３０日〜９月１日）",
     [S + "07-千夜子.ks", S + "07-千夜子２.ks", S + "07-千夜子３.ks"]),
    ("第九部　零（二千四年・二千七年・二千十一年／エピローグ）", [S + "08-ゼロ.ks"]),
]
# 特典なし（特典シーン抜き版）は本編の代替版なので、その章の末尾に置く
VARIANTS = {
    S + "01-サクラ特典なし.ks": "第二部",
    S + "02-コトハ特典なし.ks": "第三部",
    S + "03-マリ特典なし.ks": "第四部",
    S + "04-イチル特典なし.ks": "第五部",
    S + "05-シズク特典なし.ks": "第六部",
    S + "07-千夜子特典なし.ks": "第八部",
}
BATTLES = {
    "紫戦.ks": "紫戦",
    "紀伊国屋戦.ks": "紀伊国屋戦",
    "みつき戦.ks": "みつき戦",
    "シズク戦.ks": "シズク戦",
    "デビルロボ戦.ks": "デビルロボ戦",
    "魔王戦.ks": "魔王戦",
}
APPENDIX = ("附録　戦闘スクリプト（マリ線の戦闘が呼ぶ共有部品）",
            [S + "戦闘.ks", S + "戦闘2.ks", S + "test.ks"])


def base(path: str) -> str:
    return path.rsplit("/", 1)[-1]


def _to_half(s: str) -> int:
    return int("".join(str(ord(c) - 0xFF10) for c in s))


def next_day(day: str) -> str:
    """`８月２１日` -> `８月２２日`, rolling the month over at 31."""
    m = re.fullmatch(r"([０-９]{1,2})月([０-９]{1,2})日", day)
    if not m:
        return day
    mon, d = _to_half(m.group(1)), _to_half(m.group(2))
    d += 1
    if d > 31:
        d, mon = 1, mon + 1
    full = "０１２３４５６７８９"
    return f"{''.join(full[int(c)] for c in str(mon))}月{''.join(full[int(c)] for c in str(d))}日"


def build() -> tuple[list[dict], dict]:
    scripts = story_scripts()
    orig = json.loads(ORIG.read_text(encoding="utf-8"))
    body = [r for r in orig["records"] if r["kind"] in TEXT_KINDS and r["text"]]
    body_c = sum(len(r["text"]) for r in body)

    # --- 逐文件切平铺本（路径顺序必须与 engine_kirikiri_ks.main 一致）-------
    parsed: dict[str, dict] = {}
    pos = 0
    for name in sorted(scripts):
        recs, events = walk(scripts[name])
        flat = [r for r in K.parse_ks(scripts[name]) if r["text"]]
        if [(r["kind"], r["speaker"], r["text"]) for r in recs] != [
            (r["kind"], r["speaker"], r["text"]) for r in flat
        ]:
            raise SystemExit(f"{name}: walk() 与 parse_ks 不一致")
        if recs:
            chunk = body[pos : pos + len(recs)]
            if [(r["kind"], r["speaker"], r["text"]) for r in chunk] != [
                (r["kind"], r["speaker"], r["text"]) for r in recs
            ]:
                raise SystemExit(f"{name}: 平铺本第 {pos} 段起对不上")
            pos += len(recs)
        b = P.markers(scripts[name])["scenes"]
        parsed[base(name)] = {
            "recs": recs,
            "events": events,
            "banner": (f"{b[0]['date']}-{b[0]['idx']}" if b else ""),
        }
    if pos != len(body):
        raise SystemExit(f"逐文件切分覆盖 {pos} / {len(body)} 段")
    replay = [r for name in sorted(scripts) for r in parsed[base(name)]["recs"]]
    if [r["text"] for r in replay] != [r["text"] for r in body]:
        raise SystemExit("按路径顺序拼回与原书不一致，切分不可信")
    print(f"逐文件切分：{len(scripts)} 个 .ks，按路径顺序拼回与原书逐条一致 ✓")

    used: set[str] = set()
    out: list[dict] = []
    rows: list[dict] = []

    def battle_recs(storage: str) -> list[dict]:
        recs = parsed[storage]["recs"] if storage in parsed else []
        used.add(storage)
        return recs

    for title, files in PARTS + [APPENDIX]:
        out.append({"kind": "part", "speaker": "", "text": title})
        segs: list[dict] = []

        def seg(name: str) -> dict:
            s = {"title": name, "recs": []}
            segs.append(s)
            return s

        cur = seg(f"▸ {base(files[0])}") if files else seg("▸ （空）")
        last_day = ""  # 直前の日付（日付を書いていない見出しの推定に使う）
        for fname in files:
            f = base(fname)
            if f not in parsed:
                raise SystemExit(f"未解析到 {f}")
            recs, events = parsed[f]["recs"], parsed[f]["events"]
            used.add(f)
            if not recs:
                continue
            pos = 0
            if (
                f != base(files[0])
                and f not in {base(v) for v in VARIANTS}
                and not (events and events[0]["kind"] == "label" and events[0]["idx"] == 0)
            ):
                # ラベルの無いファイル頭（＝前の場面の続き／別バナー扱い）に区切りを置く
                ban = parsed[f]["banner"]
                cur = seg(f"▸ {f}" + (f"　（バナー {ban}）" if ban else "　（バナー・見出しともに無し）"))
            for ev in events:
                if ev["kind"] == "call" and ev["storage"] in BATTLES:
                    # 戦闘は [call] の位置に差し込む。節（章）は割らず、見出しだけ
                    # 立てる：call はサブルーチン呼び出しで、戻ったあと同じ場面が続く。
                    cur["recs"].extend(recs[pos : ev["idx"]])
                    pos = ev["idx"]
                    cur["recs"].append(
                        {
                            "kind": "section",
                            "speaker": "",
                            "text": f"◆ 魔法使いマリー　{BATTLES[ev['storage']]}"
                            f"（{ev['storage']}・`[call]` の位置に挿入）",
                        }
                    )
                    cur["recs"].extend(battle_recs(ev["storage"]))
                    continue
                if ev["kind"] != "label":
                    continue
                if (
                    f == base(files[0])
                    and ev is events[0]
                    and ev["idx"] == 0
                    and ev["title"].replace("　", "") in f.replace("　", "")
                ):
                    # 章の先頭ファイル頭の飾り見出し（*start|プロローグ）は節名と重なる
                    continue
                if ev["idx"] > pos:
                    cur["recs"].extend(recs[pos : ev["idx"]])
                    pos = ev["idx"]
                if ev["title"].startswith("魔法使いマリー"):
                    # 直後の [call] が ◆ 見出しを出すので、ここでは何もしない
                    continue
                if is_day(ev["title"]):
                    last_day = re.search(r"[０-９]{1,2}月[０-９]{1,2}日", ev["title"]).group(0)
                    cur = seg(f"▸ {ev['title']}　〔{f}〕")
                elif re.fullmatch(r"[^\s　]*[０-９]+日目", ev["title"]) and last_day:
                    guess = next_day(last_day)
                    cur = seg(f"▸ ※{guess}（推定・スクリプトに日付なし）　{ev['title']}　〔{f}〕")
                    last_day = guess
                else:
                    cur = seg(f"▸ {ev['title']}　〔{f}〕")
            cur["recs"].extend(recs[pos:])

        # 特典なし版はこの章の末尾に
        for v, owner in VARIANTS.items():
            if not owner or not title.startswith(owner):
                continue
            f = base(v)
            if f not in parsed or not parsed[f]["recs"]:
                continue
            used.add(f)
            segs.append(
                {
                    "title": f"※ 特典なし版　{f}　（本編と重なる代替版）",
                    "recs": parsed[f]["recs"],
                }
            )

        # 短すぎる節は「次の節へ」吸収する（見出しだけの章を作らない）。
        # 前に吸収すると次の見出し（本物の日付）が消えてしまう。
        merged: list[dict] = []
        carry: list[dict] = []
        for i, s in enumerate(segs):
            body_recs = carry + s["recs"]
            carry = []
            if not body_recs:
                continue
            if len(body_recs) < MIN_SEG and i < len(segs) - 1:
                carry = body_recs
                continue
            s["recs"] = body_recs
            merged.append(s)
        if carry:
            if merged:
                merged[-1]["recs"].extend(carry)
            else:
                merged.append({"title": f"▸ {base(files[0])}", "recs": carry})

        seen: collections.Counter[str] = collections.Counter()
        n_tot = c_tot = 0
        for s in merged:
            t = s["title"]
            if seen[t]:
                t += "（続）"
            seen[s["title"]] += 1
            out.append({"kind": "section", "speaker": "", "text": t})
            out.extend(s["recs"])
            out.append({"kind": "pagebreak", "speaker": "", "text": ""})
            n = sum(1 for r in s["recs"] if r["kind"] in TEXT_KINDS)
            c = sum(len(r["text"]) for r in s["recs"] if r["kind"] in TEXT_KINDS)
            n_tot += n
            c_tot += c
        out.append({"kind": "pagebreak", "speaker": "", "text": ""})
        rows.append({"title": title, "n": n_tot, "c": c_tot, "segs": len(merged)})
        print(f"  {title[:34]:<36} {n_tot:>6} 段 {c_tot:>7} 字  {len(merged)} 節")

    # --- 未収録の確認（何も残らないこと）----------------------------------
    rest = [f for f, v in parsed.items() if v["recs"] and f not in used]
    if rest:
        raise SystemExit(f"未収録の脚本がある（取りこぼし）: {rest}")
    return out, {"body": body, "body_c": body_c, "rows": rows}


def main() -> int:
    out, info = build()
    body, body_c = info["body"], info["body_c"]
    new_body = [r for r in out if r["kind"] in TEXT_KINDS]
    new_c = sum(len(r["text"]) for r in new_body)
    print(f"\n正文：新 {len(new_body)} 段 / {new_c} 字   原 {len(body)} 段 / {body_c} 字   差 {new_c - body_c:+d}")
    if len(new_body) != len(body) or new_c != body_c:
        raise SystemExit("字数/段数不守恒，拒绝写盘")
    if collections.Counter((r["kind"], r["speaker"], r["text"]) for r in new_body) != collections.Counter(
        (r["kind"], r["speaker"], r["text"]) for r in body
    ):
        raise SystemExit("正文多重集与原书不一致")
    print("正文多重集（kind/text）与原书一致 ✓")

    en = sum(1 for r in new_body if r["text"].isascii())
    ja = sum(1 for r in new_body if any("\u3040" <= c <= "\u30ff" for c in r["text"]))
    print(f"英日并列：全 ASCII 正文 {en} 段、含假名 {ja} 段，合计 {en + ja} / {len(new_body)}"
          f"（同一句的英文行与日文行都在，未删任一种）")

    p = write_book(
        root=ROOT,
        records=out,
        file="kirikiri:merged",
        codec="utf-16le",
        engine="kirikiri",
        tag="生肉",
        title="Seven Days（七日間×ルート 重排）",
        note=(
            "从平铺本重排：部=章（ルート。プロローグ／サクラ／コトハ／マリ／イチル／シズク／"
            "ネネ／千夜子／零），节=日（各 .ks 的 *label|７月２０日　サクラ１日目 场景选择标签，"
            "剧本本身就是「与每位女主角共度七日」，七条线按 7/20〜9/1 顺序排开）。"
            "英日并列保持原样：每句对白在 [if FBFPrepareLanguage()==0]/[else] 两支里各有一份，"
            "两种语言一字未删。魔法使いマリー 的六个战斗脚本按 03-マリ.ks 里的 [call] 位置插入；"
            "戦闘.ks/戦闘2.ks 是共享战斗 UI 部品，放附録不重复。特典なし 版为同章替代版，附在该章末尾。"
            "源 .ks 实为 UTF-16LE（带 BOM），平铺本 codec 字段记为 cp932；本版按实际改写。"
        ),
    )
    d = json.loads(p.read_text(encoding="utf-8"))
    got = [r for r in d["records"] if r["kind"] in TEXT_KINDS]
    got_c = sum(len(r["text"]) for r in got)
    print(f"落盘自检：正文 {len(got)} 段 / {got_c} 字  差 {got_c - body_c:+d}")
    assert len(got) == len(body) and got_c == body_c
    assert collections.Counter((r["kind"], r["speaker"], r["text"]) for r in got) == collections.Counter(
        (r["kind"], r["speaker"], r["text"]) for r in body
    ), "落盘后正文集合变化"
    parts = sum(1 for r in out if r["kind"] == "part")
    secs = sum(1 for r in out if r["kind"] == "section")
    print(f"标记：part {parts} / section {secs} / pagebreak "
          f"{sum(1 for r in out if r['kind'] == 'pagebreak')}")
    print(f"stats：{d['stats']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
