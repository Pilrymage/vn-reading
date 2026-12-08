#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Build single-route record sets for 月姬 from a published walkthrough.

The walkthrough lists, in order, the choices one specific route takes. Each of
those maps onto one `skipNN` slot of the script. Slots the walkthrough never
mentions belong to other routes, so a single-route book drops them instead of
defaulting to their first option (defaulting is what makes a route book read
like a different story than the guide).

Prose is still emitted for every scene: without a reachability proof from the
engine's own flags, dropping scenes could delete real text, so only the *choices*
are narrowed and the result is reported honestly.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nscripter_route as R  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
SCRIPT = Path(r"F:\Galgame\_extract\059-Tsukihime\月姬 v1.6\0.txt")

# Arcueid True End — index = position in the script's choice order,
# value = the wording the guide implies (汉化措辞).
ARCEUID_TRUE: dict[int, str] = {
    0: "还差几分钟班会就开始了",      # 1  head to homeroom
    1: "留在教室里吃午饭",            # 2  eat in class
    2: "留在教室里吃午饭",            # 2  (menu redrawn)
    3: "差不多也该做好心理准备",       # 3  head back to the mansion
    4: "妹妹秋叶的事",                # 4  about my sister Akiha
    5: "去客厅和秋叶说说话",           # 5  sitting room
    6: "去看看情形",                  # 6  go check it out  -> Near Side
    7: "跟秋叶打招呼",                # 7  greet Akiha
    8: "留在教室吧",                  # 8  in the classroom
    9: "去茶道部露个面吧",             # 8  tea ceremony room
    10: "这是，多么可怕的噩梦啊",       # 9  just a bad dream
    11: "还是聊聊秋叶的事吧",          # 10 talk about Akiha
    12: "帮她吧",                     # 11 I'll cooperate
    13: "放心不下这家伙",              # 12 can't leave her alone
    14: "稍微让你看看吧",              # 13 fine, just for a little bit
    16: "我去外面看看",                # 14 check what's happening outside
    17: "我还是想拒绝",                # 15 I'd like to refuse, but...
    18: "冲向尼禄",                   # 16 dash towards Nrvnqsr
    21: "先忍耐，等待机会",             # 17 bear with it and wait
    22: "老实的道歉吧",                # 18 at least apologize
    23: "去街上转转看",                # 19 go into the city
    24: "可能是爱尔奎特",              # 20 it might be Arcueid
    25: "可能是爱尔奎特",              # 20 (expanded menu)
    26: "出去走廊和她说话",             # 21 talk to her in the hallway
    27: "漫无目的地寻找爱尔奎特",        # 22 search aimlessly
    29: "立刻向中庭进发",              # 23 go to the courtyard
    30: "也要对翡翠老实说",             # 24 tell Hisui the truth
    31: "就按秋叶说的做吧",             # 25 do as Akiha says
    32: "和爱尔奎特一起吧",             # 26 go with Arcueid
    33: "那是因为你讨厌我吧",           # 27 because you hate me
    34: "带她去电影院",                # 28 take her to the movie theater
    35: "问问爱尔奎特的爱好",           # 29 her hobbies, history, sizes
    36: "去闹市区搜寻",                # 30 look in the commercial district
    37: "她一定讨厌这样",              # 31 can't do what she doesn't want
    38: "再等一会儿",                 # 32 still wait
    39: "再等一会儿",                 # 33 still wait
    40: "再等一会儿",                 # 34 still wait
    41: "留在公园这里",                # 35 wait here in the park
    42: "徒劳地寻找爱尔奎特",           # 36 even if useless, look for her
    109: "不能忘了爱尔奎特",           # 37 good end
}

ROUTES = {"arcueid-true": ARCEUID_TRUE}


def main() -> int:
    name = sys.argv[1] if len(sys.argv) > 1 else "arcueid-true"
    route = ROUTES[name]
    recs, trace = R.read(SCRIPT, [])

    chosen: dict[int, str] = {}
    missing: list[int] = []
    for idx, want in route.items():
        if idx >= len(trace):
            missing.append(idx)
            continue
        opts = trace[idx]["options"]
        hit = next((o for o in opts if R.matches(o, want)), None)
        if hit is None:
            missing.append(idx)
            continue
        chosen[idx] = hit

    out_records: list[dict] = []
    choice_i = -1
    offset = 0
    dropped = 0
    for rec in recs:
        if not rec.get("text"):
            continue
        if rec["kind"] != "choice":
            out_records.append({"kind": rec["kind"], "speaker": rec["speaker"], "text": rec["text"]})
            offset += 1
            continue
        choice_i += 1
        if choice_i in chosen:
            out_records.append({"kind": "choice", "speaker": "", "text": chosen[choice_i]})
        else:
            dropped += 1

    out = DATA / "nitro_records" / f"059-Tsukihime-{name}.json"
    out.write_text(
        json.dumps(
            {
                "root": f"059-Tsukihime-{name}",
                "file": "nscripter-route",
                "tag": "熟肉",
                "route": name,
                "records": out_records,
                "status": [],
            },
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )
    print(f"{name}: 保留 {len(out_records)} 段 | 采纳选择 {len(chosen)}/{len(route)} | 丢弃他线选择 {dropped}")
    if missing:
        print(f"  未匹配的攻略步: {missing}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
