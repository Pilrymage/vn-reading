#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""060-Kagetsu Tohya 结构探针（只读）。

目的：把平铺记录里的每一条正文，回接到 nscript.dat 里的 `*label` 上，
从而知道「这一段属于哪一幕」。做法是复制 `engine_nscripter.parse_script`
的行走查逻辑，额外记下当前 label，然后要求
「带 label 的逐条输出」与记录文件 **完全一致**（段数、字数、顺序）。

用法：  python build_kagetsu_probe.py [--labels] [--scenes] [--flat]
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import engine_nscripter as NS  # noqa: E402
import emit  # noqa: E402

DATA = TOOLS.parent / "data"
RECORD = DATA / "nitro_records" / "060-Kagetsu Tohya.json"
SCRIPT = Path(r"F:\Galgame\_extract\060-Kagetsu Tohya\月姬 歌月十夜\nscript.dat")

LABEL = re.compile(r"^\*([A-Za-z0-9_]*)")


def parse_labelled(text: str) -> list[tuple[str, dict]]:
    """`parse_script` 的镜像，每条输出额外带当前 label。

    与 `NS.parse_script` 逐行同构；唯一的区别是不丢弃 `*label`，
    而是把它记进 `cur`。若两者产出不一致，本探针会在 main 里报错。
    """
    out: list[tuple[str, dict]] = []
    speaker = ""
    in_define = False
    pending_name = ""
    pending: list[str] = []
    cur = ""
    for raw in text.splitlines():
        s = raw.rstrip("\r").strip()

        if "\ufffd" in s:
            continue

        m_lab = LABEL.match(s)
        if m_lab and not pending:
            cur = m_lab.group(1)
            in_define = cur.lower() in ("define", "config", "header")
            continue

        if pending:
            pending.append(s)
            if not s.endswith(","):
                stmt = " ".join(pending)
                for opt in NS.parse_choices(stmt):
                    out.append((cur, {"kind": "choice", "speaker": "", "text": opt}))
                pending = []
            continue

        if s.startswith(";"):
            m = NS.COMMENT_SPEAKER.match(s)
            if m:
                pending_name = m.group(1).strip()
            continue
        if not s or s[0] in ";*" or s.startswith("//"):
            if s.startswith("*"):
                in_define = s[1:].split()[0].lower() in ("define", "config", "header") if len(s) > 1 else False
            continue
        if in_define:
            continue
        if s == "\\":
            out.append((cur, {"kind": "pagebreak", "speaker": "", "text": ""}))
            continue

        m = NS.SPEAKER.match(s)
        if m:
            speaker = m.group(1).strip()
            rest = NS.strip_inline(m.group(2).strip().strip('"'))
            if rest:
                out.append((cur, {"kind": "text", "speaker": speaker, "text": rest}))
            continue

        cm = NS.CMD.match(s)
        if cm:
            token = cm.group(0).strip().strip(",").lower()
            if token in ("select", "selgosub", "selnum", "csel", "sellabel"):
                if not s.endswith(","):
                    for opt in NS.parse_choices(s):
                        out.append((cur, {"kind": "choice", "speaker": "", "text": opt}))
                else:
                    pending = [s]
                continue
            continue

        if s.startswith('"') and s.endswith('"') and len(s) > 1:
            s = s[1:-1]
        body = NS.strip_inline(s)
        if (
            not body
            or body in NS.UI_LINES
            or NS.UI_PAT.match(body)
            or NS.UI_SKIP_PAT.match(body)
            or NS.JUNK_PAT.match(body)
        ):
            continue

        m_route = re.search(r'"?\s*,\s*\*([A-Za-z0-9_]+)\s*,?\s*$', body)
        body = re.sub(r'"?\s*,\s*\*[A-Za-z0-9_]+\s*,?\s*$', "", body).strip().strip('"').strip()
        body = re.sub(r'"?\s*,\s*\*[A-Za-z0-9_]+.*$', "", body).strip().strip('"').strip()
        if not body:
            continue
        m_id = re.match(r"^([a-z][a-z0-9_]{1,10})(?=[「『（(])", body)
        if m_id and pending_name:
            body = body[m_id.end():].lstrip()
            out.append((cur, {"kind": "speech", "speaker": pending_name, "text": body}))
            continue
        out.append(
            (
                cur,
                {
                    "kind": "choice" if m_route else "text",
                    "speaker": pending_name or speaker,
                    "text": body,
                },
            )
        )
    return out


def label_spans(text: str) -> list[tuple[str, int, int]]:
    """(label, start, end) 物理顺序；end 为下一 label 的起点。"""
    hits = [(m.start(1) - 1, m.group(1)) for m in re.finditer(r"^\*([A-Za-z0-9_]*)", text, re.M)]
    out = []
    for i, (pos, name) in enumerate(hits):
        nxt = hits[i + 1][0] if i + 1 < len(hits) else len(text)
        out.append((name, pos, nxt))
    return out


def load_book() -> tuple[list[dict], dict]:
    d = json.loads(RECORD.read_text(encoding="utf-8"))
    return d["records"], d


def main() -> int:
    text = NS.trim_leading_system(NS.decode_nsc(SCRIPT.read_bytes()))
    labelled = NS.split_bracket_speakers([r for _l, r in parse_labelled(text)])
    labs = [l for l, _r in parse_labelled(text)]
    # split_bracket_speakers may drop records; keep label list aligned by redoing
    # the same post-pass on (label, record) pairs.
    pairs: list[tuple[str, dict]] = []
    for lab, rec in parse_labelled(text):
        t = rec.get("text") or ""
        done = False
        if t.startswith("["):
            m = NS.INLINE_SPEAKER.match(t)
            if m:
                name = m.group(1).strip()
                rest = (m.group(3) or "").strip("\u3000 ")
                if not rest:
                    done = True
                else:
                    kind = "speech" if rest.startswith(("「", "『", "（", "(")) else rec.get("kind", "text")
                    pairs.append((lab, {**rec, "kind": kind, "speaker": name, "text": rest}))
                    done = True
        if not done:
            pairs.append((lab, rec))

    book, meta = load_book()
    same = [r for _l, r in pairs] == book
    print(f"原书 {len(book)} 段 / {meta['stats']['chars']} 字")
    print(f"重放 {len(pairs)} 段 / {sum(len(r['text']) for _l, r in pairs if r['kind'] in emit.TEXT_KINDS)} 字")
    print("逐条一致:", same)
    if not same:
        for i, (a, b) in enumerate(zip(book, [r for _l, r in pairs])):
            if a != b:
                print(f"  首个差异 @{i}\n    book={a}\n    replay={b}")
                break
        print("  book 多:", len(book) - len(pairs))

    spans = label_spans(text)
    chars = defaultdict(int)
    recs = defaultdict(int)
    kinds = defaultdict(Counter)
    for lab, rec in pairs:
        recs[lab] += 1
        chars[lab] += len(rec["text"])
        kinds[lab][rec["kind"]] += 1

    if "--labels" in sys.argv:
        print(f"\n{'label':<22}{'段':>6}{'字':>8}  首个正文")
        for name, a, b in spans:
            if not recs[name]:
                continue
            first = ""
            for lab, rec in pairs:
                if lab == name:
                    first = rec["text"]
                    break
            print(f"{name:<22}{recs[name]:>6}{chars[name]:>8}  {first[:46]}")
        print(f"\n有正文的 label {sum(1 for s in spans if recs[s[0]])} / 全部 {len(spans)}")
        print("无正文 label:", [s[0] for s in spans if not recs[s[0]]][:40])

    if "--scenes" in sys.argv:
        # f 派发块里 gosub *sNNN 的映射
        print("\n=== f → gosub 目标 ===")
        for name, a, b in spans:
            if not name.startswith("f"):
                continue
            body = text[a:b]
            tgt = re.findall(r"gosub\s+\*([A-Za-z0-9_]+)", body)
            sel = re.findall(r"\*([A-Za-z0-9_]+)", body)
            if tgt:
                print(f"{name:<10} gosub {tgt}  文本{recs[name]:>4}段")
        print("\n=== s/se 序号分布 ===")
        nums = sorted(int(m.group(1)) for m in (re.match(r"^(?:se|s)(\d+)", n) for n, _a, _b in spans) if m)
        print("min", nums[0], "max", nums[-1], "count", len(nums))
        print("百位:", Counter(n // 100 for n in nums).most_common())

    if "--flat" in sys.argv:
        print("\n=== 前 40 条（label / kind / text） ===")
        for lab, rec in pairs[:40]:
            print(f"{lab:<14}{rec['kind']:<8}{rec['text'][:52]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
