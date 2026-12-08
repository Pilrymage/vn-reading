#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""021-Chaos;Head: rebuild the book with speakers + chapter/scene structure.

Two defects of the flat record
------------------------------
1. **No speakers.**  The earlier pass kept every `Say` node but dropped `who`,
   so 39,798 of 39,803 records became `narration` and only 5 stayed `speech`.
   Re-walking the AST shows why: this port stores *every* line as
   `Say(who=None, what="…")` — there is no `who` anywhere, and no
   `define x = Character("…")` either (the pickled `PyCode` carries no source).
   The speaker therefore has to come from the one place the script does record
   it: `voice "ch01_00100010ta"` — the **two-letter suffix is the voice's
   character code**.  `SPEAKERS` below maps the codes that can be checked
   against the lines themselves (see `--codes`); unmapped codes are left
   unnamed rather than guessed.
2. **No structure.**  The book is one flat run.  The scripts do carry one:
   `voice` file names are prefixed `chNN` for chapters 1–10, and the scene unit
   is the file `sce_NNN.rpyc` itself (322 of them).  Chapters are delimited by
   where `chNN` flips, which is monotone across `sce_000…sce_233`; the tail
   `sce_234…sce_321` is the追加 route/ending block and is grouped by the
   character names its text keeps naming.

Text is never rewritten: the emitted body is the same sequence of `what`
strings as the flat book (multiset-identical, `--check`), plus the structure
records (`part` / `section`), which `emit.stats` does not count.

    python build_chaoshead_tree.py --codes   # voice-code census + samples
    python build_chaoshead_tree.py --check   # conservation against the flat book
    python build_chaoshead_tree.py --write   # tree book + rebuilt flat book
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
import engine_renpy_ast as R  # noqa: E402

ROOT = "021-Chaos;Head"
DATA = TOOLS.parent / "data"
RECORD = DATA / "nitro_records" / f"{ROOT}.json"
OUT = DATA / "nitro_records" / f"{ROOT}-tree.json"
GAME = Path(r"F:\Galgame\_extract\021-Chaos;Head\game")

VOICE = re.compile(r'voice\s+"([^"]+)"')
CHAP = re.compile(r"^ch(\d+)_")

# Code -> display name.  Only codes whose lines can be checked against the text
# are mapped; the evidence per code is printed by `--codes`.
SPEAKERS = {
    "ta": "拓巳",   # 主视角；voice 也挂在拓巳的独白上
    "ri": "梨深",   # 「和另一个你成功接触了吗？」
    "yu": "優愛",
    "na": "七海",   # 「笨老哥～～！」
    "ko": "梢",
    "se": "星来",   # 「拓拓，你只要一直呆在这个房间里就好了」
    "su": "諏訪",
    "ay": "綾瀬",
    "mi": "三住",   # 「哟，阿拓！」
}
CODE_EVIDENCE = {k: v for k, v in SPEAKERS.items()}

# names used to describe a scene's cast in the structure records
CAST = ["拓巳", "梨深", "七海", "優愛", "优爱", "星来", "苍井", "蒼井", "梢", "绫濑", "綾瀬",
        "诹访", "諏訪", "判", "百濑", "濑名", "野吕濑", "三住", "美爱"]

TAIL_FROM = 234
QUOTE_OPEN = ("「", "『", "“", "‘")


def scene_files() -> list[Path]:
    return sorted((GAME / "script").glob("sce_*.rpyc"), key=lambda p: int(p.stem.split("_")[1]))


def walk(node, out: list[tuple[str, str]], depth: int = 0) -> None:
    """Document-order walk: ('voice'|'label'|'say', payload)."""
    if depth > 60 or node is None:
        return
    if isinstance(node, (list, tuple)):
        for x in node:
            walk(x, out, depth + 1)
        return
    if isinstance(node, dict):
        for x in node.values():
            walk(x, out, depth + 1)
        return
    if not isinstance(node, R.Stub):
        return
    cls = type(node).__name__
    if cls == "UserStatement":
        ln = getattr(node, "line", None)
        if isinstance(ln, str) and ln.startswith("voice"):
            out.append(("voice", ln))
    elif cls == "Label":
        nm = getattr(node, "name", None)
        if isinstance(nm, str):
            out.append(("label", nm))
    else:
        w = getattr(node, "what", None)
        if isinstance(w, str) and w.strip():
            out.append(("say", w.strip()))
    for k, v in list(node.__dict__.items()):
        if k in ("what", "who"):
            continue
        if isinstance(v, (R.Stub, list, tuple)):
            walk(v, out, depth + 1)


def events() -> list[dict]:
    """Every scene file's ordered events, plus the system script's text.

    `game/system/script.rpyc` is where the two `成就已解锁` lines live; the flat
    book has them at its very end, so it is walked last.
    """
    out: list[dict] = []
    files = scene_files() + [GAME / "system" / "script.rpyc"]
    for p in files:
        ast = R.load_ast(p)
        if ast is None:
            continue
        body = ast[1] if isinstance(ast, tuple) and len(ast) == 2 else ast
        ev: list[tuple[str, str]] = []
        walk(body, ev)
        m = re.search(r"sce_(\d+)", p.stem)
        out.append({"kind": "file", "file": p.relative_to(GAME).as_posix(), "stem": p.stem,
                    "dir": p.parent.name, "sce": int(m.group(1)) if m else -1, "ev": ev})
    return out


def chapter_of(files: list[dict]) -> dict[str, str]:
    """sce stem -> chapter number, from `voice "chNN_…"` names (majority per file)."""
    chap: dict[str, str] = {}
    last = ""
    for f in files:
        cnt = Counter()
        for k, v in f["ev"]:
            if k != "voice":
                continue
            m = VOICE.search(v)
            if not m:
                continue
            mm = CHAP.match(m.group(1))
            if mm:
                cnt[mm.group(1)] += 1
        if cnt:
            last = cnt.most_common(1)[0][0]
            chap[f["stem"]] = last
        else:
            chap[f["stem"]] = last
    return chap


def dominant(text: str) -> list[tuple[str, int]]:
    cnt = [(nm, text.count(nm)) for nm in CAST]
    return sorted([(c, nm) for nm, c in cnt if c], reverse=True)[:3]


def build() -> tuple[list[dict], dict]:
    files = events()
    chap = chapter_of(files)
    # ---- records, with the voice that precedes each line as its speaker ----
    anno: list[dict] = []
    for f in files:
        if f["stem"] == "script" and f["dir"] == "system":
            # the port's achievement notice: no voice, no chapter
            for k, v in f["ev"]:
                if k == "say":
                    anno.append({"file": f["file"], "stem": f["stem"], "sce": -1, "chap": "",
                                 "label": "", "who": "", "code": "", "text": v})
            continue
        pend = ""
        lab = ""
        for k, v in f["ev"]:
            if k == "voice":
                m = VOICE.search(v)
                if m and m.group(1).strip() != "sustain":
                    pend = m.group(1)[-2:]
            elif k == "label":
                lab = v
            else:
                anno.append(
                    {
                        "file": f["file"],
                        "stem": f["stem"],
                        "sce": f["sce"],
                        "chap": chap.get(f["stem"], ""),
                        "label": lab,
                        "who": SPEAKERS.get(pend, ""),
                        "code": pend,
                        "text": v,
                    }
                )
                pend = ""

    # ---- parts ----
    main = [a for a in anno if a.get("sce", -1) >= 0 and a["sce"] < TAIL_FROM]
    tail = [a for a in anno if a.get("sce", -1) >= TAIL_FROM]
    appendix = [a for a in anno if a.get("sce", -1) < 0]

    chapters: list[tuple[str, int, int]] = []
    for i, a in enumerate(main):
        if not a["chap"]:
            continue
        if chapters and chapters[-1][0] == a["chap"]:
            chapters[-1] = (a["chap"], chapters[-1][1], i + 1)
        else:
            chapters.append((a["chap"], i, i + 1))
    # a chapter that only holds a few records is a branch jump-back; fold it in
    parts: list[dict] = []
    for ch, lo, hi in chapters:
        if parts and (hi - lo) < 40:
            parts[-1]["hi"] = hi
            parts[-1]["chaps"].append(ch)
            continue
        parts.append({"chaps": [ch], "lo": lo, "hi": hi})
    # chapters must stay in first-appearance order 1..10; reopen a jump-back
    order: list[dict] = []
    for p in parts:
        if order and int(p["chaps"][0]) <= int(order[-1]["chaps"][0]):
            order[-1]["hi"] = p["hi"]
            order[-1]["chaps"].extend(p["chaps"])
            continue
        order.append(p)
    parts = order

    # ---- tail: route / ending block grouped by the names the text keeps using
    tail_blocks: list[dict] = []
    stems: list[dict] = []
    for a in tail:
        if not stems or stems[-1]["stem"] != a["stem"]:
            stems.append({"stem": a["stem"], "n": 0, "text": ""})
        stems[-1]["n"] += 1
        stems[-1]["text"] += a["text"]
    blocks: list[dict] = []
    for s in stems:
        dom = dominant(s["text"])
        name = dom[0][1] if dom and dom[0][0] >= 2 else ""
        s["name"] = name
        s["dom"] = dom
        if blocks and blocks[-1]["name"] == name:
            blocks[-1]["stems"].append(s["stem"])
            blocks[-1]["n"] += s["n"]
            continue
        blocks.append({"name": name, "stems": [s["stem"]], "n": s["n"]})
    merged: list[dict] = []
    for b in blocks:
        if merged and len(b["stems"]) < 2:
            merged[-1]["stems"].extend(b["stems"])
            merged[-1]["n"] += b["n"]
            continue
        merged.append(b)
    again: list[dict] = []
    for b in merged:
        if again and again[-1]["name"] == b["name"] and b["name"]:
            again[-1]["stems"].extend(b["stems"])
            again[-1]["n"] += b["n"]
            continue
        again.append(b)
    merged = again
    tail_blocks = merged

    # ---- emit ----
    out: list[dict] = []
    ordinal = ["第一部", "第二部", "第三部", "第四部", "第五部", "第六部", "第七部", "第八部",
               "第九部", "第十部", "第十一部", "第十二部", "第十三部", "第十四部", "第十五部",
               "第十六部", "第十七部", "第十八部", "第十九部", "第二十部"]
    k = 0
    for p in parts:
        lo, hi = p["lo"], p["hi"]
        seg = anno[lo:hi]
        n = len(seg)
        c = sum(len(a["text"]) for a in seg)
        ch = p["chaps"][0]
        ordn = ordinal[k] if k < len(ordinal) else f"第{k+1}部"
        stems_in = list(dict.fromkeys(a["stem"] for a in seg))
        out.append({"kind": "part", "speaker": "",
                    "text": f"{ordn}　第{int(ch)}章（{stems_in[0]}–{stems_in[-1]}｜{n} 段 / {c} 字）"})
        k += 1
        out.extend(emit_sections(seg))
        out.extend({"kind": kind_of(a), "speaker": a["who"], "text": a["text"]} for a in seg)
    for b in tail_blocks:
        seg = [a for a in tail if a["stem"] in set(b["stems"])]
        n = len(seg)
        c = sum(len(a["text"]) for a in seg)
        ordn = ordinal[k] if k < len(ordinal) else f"第{k+1}部"
        k += 1
        tag = f"支线：{b['name']}" if b["name"] else "支线／结局（未定角色）"
        out.append({"kind": "part", "speaker": "",
                    "text": f"{ordn}　{tag}（{b['stems'][0]}–{b['stems'][-1]}｜{n} 段 / {c} 字）"})
        out.extend(emit_sections(seg))
        out.extend({"kind": kind_of(a), "speaker": a["who"], "text": a["text"]} for a in seg)
    if appendix:
        ordn = ordinal[k] if k < len(ordinal) else f"第{k+1}部"
        out.append({"kind": "part", "speaker": "",
                    "text": f"{ordn}　附录　成就提示（system/script.rpyc｜{len(appendix)} 段）"})
        out.extend({"kind": kind_of(a), "speaker": a["who"], "text": a["text"]} for a in appendix)

    info = {
        "files": len(files),
        "say": len(anno),
        "chars": sum(len(a["text"]) for a in anno),
        "chapters": [(ch, hi - lo) for ch, lo, hi in chapters],
        "parts": len(parts) + len(tail_blocks),
        "tail_blocks": [{"name": b["name"], "n": b["n"], "stems": b["stems"][0] + "–" + b["stems"][-1]}
                        for b in tail_blocks],
        "speakers": Counter(a["who"] for a in anno).most_common(),
        "codes": Counter(a.get("code", "") for a in anno if a.get("code")).most_common(20),
    }
    return out, info


def kind_of(a: dict) -> str:
    """Quoted line = speech (speaker may be empty), plain prose = narration."""
    return "speech" if a["text"][:1] in QUOTE_OPEN else "narration"


def emit_sections(seg: list[dict]) -> list[dict]:
    """One `section` per scene file, carrying only metadata (no text copies)."""
    out: list[dict] = []
    cur = None
    for a in seg:
        if cur is None or cur["stem"] != a["stem"]:
            cur = {"stem": a["stem"], "n": 0, "chars": 0, "text": ""}
            out.append(cur)
        cur["n"] += 1
        cur["chars"] += len(a["text"])
        cur["text"] += a["text"]
    res: list[dict] = []
    for s in out:
        dom = dominant(s["text"])
        who = "　主名：" + "、".join(f"{nm}({c})" for c, nm in dom[:2]) if dom else ""
        res.append({"kind": "section", "speaker": "",
                    "text": f"▸ {s['stem']}　{s['n']} 段 / {s['chars']} 字{who}"})
    return res


def check() -> None:
    out, info = build()
    body = [r for r in out if r["kind"] in emit.TEXT_KINDS]
    flat = json.loads(RECORD.read_text(encoding="utf-8"))
    fbody = [r for r in flat["records"] if r["kind"] in emit.TEXT_KINDS]
    a = Counter(r["text"] for r in body)
    b = Counter(r["text"] for r in fbody)
    print(f"flat   {len(fbody)} 段 / {sum(len(r['text']) for r in fbody)} 字")
    print(f"new    {len(body)} 段 / {sum(len(r['text']) for r in body)} 字")
    print(f"multiset identical: {a == b}")
    if a != b:
        print("  only flat:", list((b - a).items())[:5], "only new:", list((a - b).items())[:5])
    print(f"speech {sum(1 for r in body if r['kind']=='speech')}  named "
          f"{sum(1 for r in body if r['kind']=='speech' and r['speaker'])}")
    print(f"narration {sum(1 for r in body if r['kind']=='narration')}")
    print("chapters:", info["chapters"])
    print("parts:", info["parts"])
    for b2 in info["tail_blocks"]:
        print("   tail", b2["name"], b2["n"], b2["stems"])
    print("speakers:", info["speakers"])
    print("codes:", info["codes"])


def codes() -> None:
    files = events()
    by = defaultdict(list)
    for f in files:
        pend = ""
        for k, v in f["ev"]:
            if k == "voice":
                m = VOICE.search(v)
                if m and m.group(1).strip() != "sustain":
                    pend = m.group(1)[-2:]
            elif k == "say":
                if pend:
                    by[pend].append(v)
                pend = ""
    for code, n in Counter({c: len(v) for c, v in by.items()}).most_common(24):
        print(f"=== {code}  {n}  映射={SPEAKERS.get(code, '（未定）')}")
        for s in by[code][:4]:
            print("    ", s[:70])


def write() -> None:
    out, info = build()
    body = [r for r in out if r["kind"] in emit.TEXT_KINDS]
    st = emit.stats(body)
    flat = json.loads(RECORD.read_text(encoding="utf-8"))
    ftexts = [x["text"] for x in flat["records"] if x["kind"] in emit.TEXT_KINDS]
    old = flat.get("stats") or emit.stats([x for x in flat["records"] if x["kind"] in emit.TEXT_KINDS])
    a = Counter(r["text"] for r in body)
    b = Counter(ftexts)
    assert a == b, "text multiset changed"
    seq_same = [r["text"] for r in body] == ftexts
    print(f"原书  {old['records']} 段 / {old['chars']} 字  speech={old['speech']}")
    print(f"新书  {st['records']} 段 / {st['chars']} 字  差 {st['chars']-old['chars']:+d} 字  "
          f"speech={st['speech']}  有名={sum(1 for r in body if r['kind']=='speech' and r['speaker'])}")
    print(f"与原书逐条同序: {seq_same}")
    emit.write_book(root=f"{ROOT}-tree", records=out, file=flat.get("file", ""), codec="utf-8",
                    engine="renpy", title="Chaos;Head（树状重排）",
                    note="Ren'Py .rpyc 重读：speaker 取自 voice 文件名的角色码（ta/ri/yu/na/ko/se/su/ay/mi），"
                         "part=章（voice chNN 分段）+ 支线；section=场景文件 sce_NNN。正文与原书逐条一致。")
    # the flat book itself is rebuilt with the recovered speakers: same text,
    # same order (verified above), only `speaker` and `kind` change.
    anno, _ = None, None
    flat_recs: list[dict] = []
    if seq_same:
        recs = [r for r in out if r["kind"] in emit.TEXT_KINDS]
        for r in recs:
            flat_recs.append({"kind": r["kind"], "speaker": r["speaker"], "text": r["text"]})
    else:
        flat_recs = [{"kind": kind_of_text(t), "speaker": "", "text": t} for t in ftexts]
    emit.write_book(root=ROOT, records=flat_recs, file=flat.get("file", ""), codec=flat.get("codec", "utf-8"),
                    engine=flat.get("engine", "renpy"), title=flat.get("title", ""),
                    note=flat.get("note", "") + "｜本轮重读 .rpyc：kind 按引号区分对白/旁白，"
                                                 "speaker 取自 voice 文件名的角色码（未定码留空，见 -tree 本说明）。")


def kind_of_text(text: str) -> str:
    return "speech" if text[:1] in QUOTE_OPEN else "narration"


if __name__ == "__main__":
    if "--codes" in sys.argv:
        codes()
    elif "--check" in sys.argv:
        check()
    elif "--write" in sys.argv:
        write()
    else:
        out, info = build()
        body = [r for r in out if r["kind"] in emit.TEXT_KINDS]
        print(f"records {len(body)}  chars {sum(len(r['text']) for r in body)}")
        print(f"parts {sum(1 for r in out if r['kind']=='part')}  sections {sum(1 for r in out if r['kind']=='section')}")
        print("chapters:", info["chapters"])
