#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""093-Symphonic Rain: re-cut the flat book along the game's own scene table.

`Script_Cn.pak` (HyPack) holds 185 `.kgo` scripts.  Each `.kgo` (SR10) header
carries `(start, size, count)` triples; word 4/5/6 point at the **scene-name
table**, whose records end in an ASCII name, so a script declares the scenes it
implements: `a01`, `at01_1`, `bf07`, `dt03`, `t19`, `bend`, `end`, `dl01` …

Naming scheme, decoded from those names plus `Scene.tbl` (the archive's own
228-entry scene list, which is in play order):

    a / b / d      chapter code (Ａ章 / Ｂ章 / Ｄ章)
    t f l a x      heroine chain inside a chapter:
                   t=朵鲁妲(Tortinita)  f=法珞(Falsita)  l=黎瑟(Liselsia)
                   a=雅琍(Arietta)      x=共通
    m              'tm/fm/lm/am/xm/btm' are the same chains, "M" block
    t##            the Tortinita chapter proper（Ｔ章・朵鲁妲編）
    bend / end / est / taend / tbend   endings

Container order equals `Scene.tbl` order for every script, including the
`bl05/bl08/bl09/bl10/dl06` extras, which `Scene.tbl` also lists last — so this
tool keeps the book's order and only inserts `part` / `section` records.

Usage: `python build_symphonic.py [--write] [--dump]`
"""
from __future__ import annotations

import json
import re
import struct
import sys
from collections import Counter, OrderedDict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import extract_symphonic as X  # noqa: E402
from emit import write_book  # noqa: E402

ROOT = "093-Symphonic Rain"
DATA = Path(__file__).resolve().parent.parent / "data"
FLAT = DATA / "nitro_records" / f"{ROOT}.json"
TREE = DATA / "nitro_records" / f"{ROOT}-tree.json"

SCENE_NAME = re.compile(rb"[a-z][a-z0-9_]{1,14}\x00")
CHAIN = {"t": "朵鲁妲链", "f": "法珞链", "l": "黎瑟链", "a": "雅琍链", "x": "共通"}
ENDING = {"bend": "Ｂ章结局", "end": "终章", "est": "尾声",
          "taend": "Ｔ章结局Ａ", "tbend": "Ｔ章结局Ｂ"}
PART_TITLE = {
    "a": "第一部　Ａ章（a01–a07 共通 ＋ 四线插话 at/af/al/ax）",
    "b": "第二部　Ｂ章（b01–b16 共通 ＋ 四线 bt/bf/bl/ba/bx 与 m 块）",
    "d1": "第三部　Ｄ章・前半（dx 共通 ＋ dt 朵鲁妲链）",
    "t": "第四部　Ｂ章结局与Ｔ章・朵鲁妲編（bend, t01–t31, taend/tbend）",
    "d2": "第五部　Ｄ章・法珞链与结局（df01–16, end）",
    "d3": "第六部　Ｄ章・黎瑟／雅琍链与回顾场景（dl, da, bl05/08/09/10, dl06）",
    "z": "第七部　附加脚本（scr0180–0183, scr9000, scr9999）",
}


def scenes_of(data: bytes) -> list[str]:
    u = struct.unpack_from("<16I", data, 0)
    start, size = u[4], u[5]
    if not (0x40 <= start <= len(data) and size and start + size <= len(data)):
        return []
    out = []
    pos, end = start, start + size
    while pos + 2 <= end:
        n = int.from_bytes(data[pos:pos + 2], "little")
        if n < 4 or pos + n > end:
            break
        m = SCENE_NAME.search(data[pos:pos + n])
        if m:
            out.append(m.group()[:-1].decode("latin-1"))
        pos += n
    return out


def scripts() -> list[tuple[int, str, bytes]]:
    pak = X.HyPack(X.PAK)
    out = []
    for e in pak.entries:
        if not e.name.lower().endswith(".kgo"):
            continue
        num = re.sub(r"\D", "", e.name) or "0"
        out.append((int(num), e.name, pak.read(e)))
    out.sort()
    return out


def collect_tagged(rows):
    """`extract_symphonic.collect` verbatim, but every record keeps its script."""
    records: list[dict] = []
    owners: list[int] = []
    files_with_text = files_empty = dropped = 0
    for idx, (_num, name, data) in enumerate(rows):
        pool = X.pool_of(data)
        if pool is None:
            raise RuntimeError("%s: string pool does not match its header" % name)
        if not pool:
            files_empty += 1
            continue
        files_with_text += 1
        speaker = ""
        for raw in pool:
            body = raw.replace("\u3000", " ").strip()
            if not body:
                dropped += 1
                continue
            m = X.NAME_LINE.match(body)
            if m:
                speaker = m.group(1).strip()
                continue
            if not (X.CJK.search(body) or X.LETTER.search(body)):
                dropped += 1
                continue
            if re.fullmatch(r"[\x00-\x1f]+", body):
                dropped += 1
                continue
            if body.startswith(("「", "『")):
                kind = "speech" if speaker else "narration"
            else:
                kind = "narration"
            if not X.strip_quotes(body):
                dropped += 1
                continue
            if records:
                prev = records[-1]
                same = prev["kind"] == kind and prev["speaker"] == speaker
                if ((same or not body.startswith(("「", "『", "“")))
                        and (prev["text"][-1] not in X.END_CHARS or X.FRAGMENT.match(body))):
                    prev["text"] += body
                    continue
            records.append({"kind": kind,
                            "speaker": speaker if kind == "speech" else "",
                            "text": body})
            owners.append(idx)
    for rec in records:
        rec["text"] = X.strip_quotes(rec["text"])
    keep = [(r, o) for r, o in zip(records, owners) if r["text"]]
    records = [r for r, _o in keep]
    owners = [o for _r, o in keep]
    meta = dict(scripts=len(rows), files_with_text=files_with_text,
                files_empty=files_empty, dropped=dropped)
    return records, owners, meta


def classify(names: list[str]) -> tuple[str, str]:
    """(chapter code, chain label) for one script's scene names."""
    bare = [n for n in names]
    for n in bare:
        if n in ENDING:
            return n, ""
    for n in bare:
        if len(n) >= 2 and n[0] in "abd" and n[1] in CHAIN:
            return n[0], CHAIN[n[1]]
    for n in bare:
        if len(n) >= 2 and n[0] == "t" and n[1].isdigit():
            return "t", "朵鲁妲編"
        if len(n) >= 2 and n[0] in "abd":
            return n[0], "共通"
    return "?", ""


def bands(rows, tags) -> list[str]:
    """Part key per script, following the container order.

    A script with no scene table at all is an extra/test script (`scr9000` is the
    localisation check, `scr9999` the SE test); a `z##` scene is a dev scene and
    simply inherits the chapter it sits in.
    """
    keys: list[str] = []
    seen_t = seen_d3 = False
    prev = "a"
    for idx, _row in enumerate(rows):
        ch, chain = classify(tags[idx])
        if not tags[idx] or ch in ("z", "?"):
            keys.append(prev)          # extra / dev script: stays in its chapter
            continue
        if ch in ("bend", "taend", "tbend", "t"):
            keys.append("t")
            seen_t = True
            prev = "t"
            continue
        if ch == "est":
            keys.append(prev)          # 尾声 with no text: stays where it is
            continue
        if ch == "a":
            keys.append("a")
            prev = "a"
        elif ch == "b":
            key = "d3" if seen_d3 else "b"
            keys.append(key)
            prev = key
        elif ch == "end":
            keys.append("d2")
            prev = "d2"
        else:                                      # chapter Ｄ
            if not seen_t:
                keys.append("d1")
                prev = "d1"
            elif chain in ("黎瑟链", "雅琍链"):
                keys.append("d3")
                seen_d3 = True
                prev = "d3"
            else:
                keys.append("d2")
                prev = "d2"
    return keys


def main() -> None:
    rows = scripts()
    tags = [scenes_of(d) for _n, _nm, d in rows]
    recs, owners, meta = collect_tagged(rows)
    flat = json.loads(FLAT.read_text(encoding="utf-8"))["records"]
    same = len(recs) == len(flat) and all(
        a["text"] == b["text"] and a["kind"] == b["kind"] and a["speaker"] == b["speaker"]
        for a, b in zip(recs, flat))
    print(f"scripts {meta['scripts']}  text {meta['files_with_text']}  "
          f"empty {meta['files_empty']}  records {len(recs)}")
    print("identical to the flat book:", same)
    if not same:
        for i, (a, b) in enumerate(zip(recs, flat)):
            if a["text"] != b["text"] or a["kind"] != b["kind"]:
                print("first divergence", i, repr(a)[:120], repr(b)[:120])
                break
        raise SystemExit(1)

    keys = bands(rows, tags)
    by_script: dict[int, list[dict]] = {}
    for r, o in zip(recs, owners):
        by_script.setdefault(o, []).append(r)
    out: list[dict] = []
    ledger = []
    cur = None
    for idx, (num, name, data) in enumerate(rows):
        mine = by_script.get(idx, [])
        if not mine:
            continue                    # 0 records: no reading matter, no heading
        key = keys[idx]
        if key != cur:
            cur = key
            out.append({"kind": "part", "text": PART_TITLE[key]})
            ledger.append({"part": PART_TITLE[key], "files": 0,
                           "records": 0, "chars": 0, "scripts": []})
        sc = tags[idx]
        chain = classify(sc)[1]
        head = "、".join(sc[:3]) + ("…" if len(sc) > 3 else "")
        label = f"{name[:-4]}　{head or '（无场景名）'}"
        if chain:
            label += f"　{chain}"
        out.append({"kind": "section", "text": label})
        out.extend({"kind": r["kind"], "speaker": r["speaker"], "text": r["text"]}
                   for r in mine)
        ledger[-1]["files"] += 1
        ledger[-1]["records"] += len(mine)
        ledger[-1]["chars"] += sum(len(r["text"]) for r in mine)
        ledger[-1]["scripts"].append(name)

    body = [r for r in out if r["kind"] not in ("part", "section")]
    print(f"\ntree records {len(out)}  body {len(body)}  "
          f"body chars {sum(len(r['text']) for r in body)}  "
          f"flat {sum(len(r['text']) for r in flat)}")
    print("body multiset identical:",
          Counter(r["text"] for r in body) == Counter(r["text"] for r in flat))
    print("body order identical:", [r["text"] for r in body] == [r["text"] for r in flat])
    print(f"structure: part {sum(1 for r in out if r['kind']=='part')}  "
          f"section {sum(1 for r in out if r['kind']=='section')}")
    for row in ledger:
        print(f"  {row['part'][:26]:<28} {row['files']:>3} 脚本 "
              f"{row['records']:>6} 段 {row['chars']:>7} 字  "
              f"[{row['scripts'][0]}…{row['scripts'][-1]}]")

    if "--dump" in sys.argv:
        for r in out[:30]:
            print(f"  [{r['kind']}] {r['text'][:70]}")

    if "--write" in sys.argv:
        note = (
            "Script_Cn.pak = HyPack(3.0)，185 个 .kgo 全部 Cocotte(type 2) 内存解码。"
            "每个 .kgo 的 SR10 头第 4/5/6 个字指向**场景名表**（首字段为记录长，记录尾是 "
            "ASCII 场景名），因此每个脚本能自报它实现的场景：a01 / at01_1 / bf07 / dt03 / t19 / "
            "bend / end / dl01 …；同包的 Scene.tbl 按游玩顺序列出全部 228 个场景名，"
            "容器内脚本顺序与它逐条一致（含末尾 bl05/bl08/bl09/bl10/dl06 回顾场景）。"
            "命名规则：a/b/d = Ａ章/Ｂ章/Ｄ章；第二字母 t/f/l/a/x = 朵鲁妲/法珞/黎瑟/雅琍/共通；"
            "t## = Ｔ章・朵鲁妲編。正文顺序一字未动，只插入 part/section 并标注每个脚本的场景名与所属链。"
        )
        write_book(root=f"{ROOT}-tree", records=out, file="Script_Cn.pak!*.kgo",
                   codec="utf-8", engine="kogado-hypatia/hypack+cocotte",
                   title="交响乐之雨 Symphonic Rain（结构重排本）", note=note)


if __name__ == "__main__":
    main()
