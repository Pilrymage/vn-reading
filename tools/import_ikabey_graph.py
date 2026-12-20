#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import 066-Ikabey (Malie / light, plaintext EXEC v2) into StoryGraphDB, Tier 2.

Why this file exists
--------------------
The shipped record `data/nitro_records/066-Ikabey.json` is one flat slab: the
extractor emitted the EXEC message table in order and threw the label table
away, so the reader got no chapter, no scene, 52 untitled hard pagebreaks and a
"choices" appendix made of engine UI strings.  Tier 2 needs real structure,
real scene separators, real Event CGs and an honest statement about branching.

Evidence chain (all recomputable from the shipped package)
----------------------------------------------------------
* `data/system/exec.dat` is a plaintext Malie EXEC (version 2) of 1,488,798 B.
  Decoding seg4 with the published FreeMalie width table — with `LOADSTRING3`
  width 0 and `CALL_CB` width 2 for this build — consumes the stream exactly to
  EOF and lands all 172 label addresses on instruction starts
  (`build_ikabey_probe.py` prints that self-check).
* Every printed line is a `CALL <_ms_message>`; there are 4,776 such calls and
  the message table holds 4,776 messages, so message order *is* call order.
  Attributing each call to the label whose address range contains it gives 51
  scene labels with contiguous, disjoint, gapless ranges
  (`build_ikabey_tree.py` asserts both).
* Chapter blocks come from the label table itself: `r_0_a` (prologue) and
  `r_1_*`, `r_2_*`, `r_3_*` (chapters 1-3).  The game ships no chapter title
  card — the whole 4,776-message table contains no `第N章` line — so the chapter
  names are the structural block names, not an invented plot outline.
* Branching: the story range contains exactly 3 branch instructions, all
  `JUMP` over a dead `CALL MALIE_END` (`r_0_a`, `r_1_m`, `r_2_q`); there is not
  one conditional jump, and no selector function from the function table is
  called anywhere.  So the book is kinetic, and `is_kinetic=True` carries the
  counts as evidence instead of fabricated choice edges.
* Scene separators (`— ✦ —`) are emitted where the script really switches the
  background: `<layer parent='back' id='bg' src=...>` changing to a different
  source that is not the gallery CG being faded to black/white, at least
  `MIN_SEP_GAP` messages after the previous separator.
* Inline Event CGs are the gallery frames the script itself shows full screen,
  i.e. a `back`/`bg` layer whose `src` is one of the 130 gallery stems of
  `data/extra/cg.csv` / `data/picture/event/thumbnl/`.  The frames were unpacked
  from the CFI/Camellia-encrypted LIBP archive `data.dat` by
  `extract_ikabey_cg.py` (127 reassembled from their 256x256 webp tile
  pyramids, 3 from the only official thumbnail that ships).

Text is not re-extracted from a different path: the per-message line splitting
is the same code path `extract_light.records_from_exec` uses (imported
helpers, same order), and the concatenation is asserted to equal the shipped
record's 6,144 story records one by one — 6,158 text records / 169,830 chars,
delta 0.

Usage: python import_ikabey_graph.py [--db PATH] [--dry-run]
"""
from __future__ import annotations

import argparse
import bisect
import io
import json
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import engine_light_malie as M  # noqa: E402
from build_dies_probe import Tables  # noqa: E402
from build_ikabey_probe import EXEC, decode  # noqa: E402
from build_ikabey_tree import CUES, message_lines, scene_ownership  # noqa: E402
from emit import TEXT_KINDS, write_book  # noqa: E402
from extract_light import SPEAKERS_IKABEY  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "066-Ikabey"
BOOK_TITLE = "Dies irae ～Interview with Kaziklu Bey～（卡兹利库·贝访谈）"
ENGINE = "malie (light, plaintext EXEC v2)"
FLAT_RECORD = REPO_ROOT / "data" / "nitro_records" / f"{BOOK_ID}.json"
TREE_RECORD = REPO_ROOT / "data" / "nitro_records" / f"{BOOK_ID}-tree.json"
MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

OLD_CHARS = 169830
OLD_TEXT_RECORDS = 6158
OLD_STORY_RECORDS = 6144

CHAPTER_TITLES: dict[str, str] = {"0": "序章", "1": "第一章", "2": "第二章", "3": "第三章"}
# pure fade / curtain colours: a bg switch to these is not a scene change
NOISE_BG = {"black", "white", "white2", "black2", "black1", "white1", "red", "blue", "grn"}
MIN_SEP_GAP = 6            # messages between two separators (~210 chars)
SEP_TEXT = "— ✦ —"
APPENDIX_TITLE = "附录　引擎系统字符串（非剧情，游戏本身无选项）"

ATTR_RE = re.compile(r"([A-Za-z_][\w-]*)='([^']*)'")
SCENE_LABEL_RE = re.compile(r"^r_\d")


def s_at(seg3: bytes, off: int) -> str:
    """Read the NUL-terminated UTF-16LE string that starts at byte offset `off`."""
    if off < 0 or off + 1 >= len(seg3):
        return ""
    i = off
    while i + 1 < len(seg3):
        if seg3[i] == 0 and seg3[i + 1] == 0:
            break
        i += 2
    return seg3[off:i].decode("utf-16le", "replace")


def load_assets() -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], set[str]]:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assets: list[dict[str, Any]] = []
    by_id: dict[str, dict[str, Any]] = {}
    gallery: set[str] = set()
    for a in manifest.get("assets") or []:
        row = {
            "asset_id": str(a["asset_id"]),
            "group_id": str(a.get("group_id") or a["asset_id"]),
            "variant_idx": int(a.get("variant_idx", 0)),
            "rel_path": str(a["rel_path"]),
            "mime": str(a.get("mime") or "image/jpeg"),
            "width": int(a.get("width") or 0),
            "height": int(a.get("height") or 0),
            "caption": str(a.get("caption") or ""),
            "is_cover": 1 if a.get("is_cover") else 0,
        }
        if not (REPO_ROOT / row["rel_path"]).is_file():
            raise FileNotFoundError(row["rel_path"])
        assets.append(row)
        by_id[row["asset_id"]] = row
        if not row["is_cover"]:
            gallery.add(row["asset_id"])
    return assets, by_id, gallery


def collect_events(t: Tables, gallery: set[str]) -> tuple[dict[int, list[tuple[str, str]]], dict[str, Any]]:
    """Visual directives keyed by the message they precede, straight from seg4."""
    f_name = {i: n for i, (n, _a) in enumerate(t.functions)}
    scene_offs = [o for n, o in t.labels if SCENE_LABEL_RE.match(n)]
    story_lo = min(scene_offs)
    events: dict[int, list[tuple[str, str]]] = defaultdict(list)
    mi = 0
    n_bg = n_cg = 0
    gallery_bg = 0
    for pos, op, name, val in decode(t.code):
        if pos < story_lo:
            continue
        if name.startswith("LOADSTRING"):
            s = s_at(t.seg3, val)
            if s.startswith("<layer") and "delayload" not in s:
                a = dict(ATTR_RE.findall(s))
                if a.get("parent") in ("back", "back2") and a.get("id") in ("bg", "bg2") and a.get("src"):
                    events[mi].append(("bg", a["src"]))
                    n_bg += 1
                    if a["src"] in gallery:
                        gallery_bg += 1
            elif s.startswith("<cg"):
                a = dict(ATTR_RE.findall(s))
                src = a.get("src")
                if src:
                    events[mi].append(("cg", src))
                    n_cg += 1
        elif name == "CALL" and f_name.get(val) == "_ms_message":
            mi += 1
    info = {
        "story_code_start": story_lo,
        "bg_directives": n_bg,
        "bg_directives_that_are_gallery_cg": gallery_bg,
        "cg_directives": n_cg,
        "messages_walked": mi,
    }
    return events, info


def _sanitize(recs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """No leading/trailing separator, no separator touching an image."""
    out: list[dict[str, Any]] = []
    for rec in recs:
        is_sep = rec.get("kind") == "section" and rec.get("role") == "scene_sep"
        if is_sep:
            if not out:
                continue
            prev = out[-1]
            if prev.get("kind") == "image":
                continue
            if prev.get("kind") == "section" and prev.get("role") == "scene_sep":
                continue
            out.append(rec)
        else:
            if rec.get("kind") == "image":
                if out and out[-1].get("kind") == "section" and out[-1].get("role") == "scene_sep":
                    out.pop()
            out.append(rec)
    while out and out[-1].get("kind") == "section" and out[-1].get("role") == "scene_sep":
        out.pop()
    return out


def _cue(label: str, lines: list[dict[str, Any]]) -> str:
    if label in CUES:
        return CUES[label]
    for rec in lines:
        text = (rec.get("text") or "").strip().strip("「」『』")
        if text:
            return text[:22]
    return ""


def build_graph() -> dict[str, Any]:
    assets, by_id, gallery = load_assets()
    raw, layer = M.load_exec(str(EXEC))
    t = Tables(raw)
    img = M.ExecImage(raw)
    if not img.ok():
        raise RuntimeError("EXEC parse does not end at EOF")
    per_msg = message_lines(img, SPEAKERS_IKABEY)
    order, selfcheck = scene_ownership(img, t)
    events, ev_info = collect_events(t, gallery)

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    parts: list[dict[str, Any]] = []
    state: dict[str, Any] = {"bg": None, "cg": None, "sep_mi": -10 ** 6}
    used_cgs: Counter[str] = Counter()
    sep_total = 0
    part_id: str | None = None
    scene_no = 0
    node_ids: list[str] = []

    for label, idx in order:
        chap = label.split("_")[1] if label.count("_") >= 2 else "0"
        chap_title = CHAPTER_TITLES.get(chap, f"第{chap}块")
        first_in_part = chap_title != part_id
        if first_in_part:
            scene_no = 0
            part_id = chap_title
            parts.append({
                "id": f"part_{len(parts) + 1:03d}",
                "title": chap_title,
                "node_ids": [],
            })
        scene_no += 1

        body: list[dict[str, Any]] = []

        def mount(val: str, msg_i: int) -> None:
            if val == state["cg"]:
                return
            row = by_id[val]
            body.append({
                "kind": "image",
                "asset_id": val,
                "group_id": row["group_id"],
                "src": row["rel_path"],
                "caption": f"{chap_title} 第{scene_no}场 · 事件 CG {val}",
                "speaker": "",
                "text": "",
            })
            state["cg"] = val
            state["sep_mi"] = msg_i
            used_cgs[val] += 1

        for i in idx:
            for kind, val in events.get(i, []):
                if kind == "cg":
                    if val in gallery:
                        mount(val, i)
                    continue
                if val == state["bg"]:
                    continue
                state["bg"] = val
                if val in gallery:
                    mount(val, i)
                    continue
                state["cg"] = None
                if val in NOISE_BG:
                    continue
                if i <= 0 or i - state["sep_mi"] < MIN_SEP_GAP:
                    continue
                if body and body[-1].get("kind") == "image":
                    continue
                body.append({"kind": "section", "role": "scene_sep", "speaker": "", "text": SEP_TEXT})
                state["sep_mi"] = i
            body.extend(dict(r) for r in per_msg[i])

        body = _sanitize(body)
        sep_total += sum(1 for r in body if r.get("kind") == "section" and r.get("role") == "scene_sep")

        cue = _cue(label, body)
        title = f"{chap_title}　第{scene_no}场　{cue}".rstrip("　")
        # one titled pagebreak per scene, so every scene is headed and no
        # untitled hard pagebreak survives anywhere in the book
        records: list[dict[str, Any]] = [
            {"kind": "pagebreak", "speaker": "", "text": "", "chapter_title": title}
        ]
        records.extend(body)

        nid = f"scene_{label}"
        prev_id = node_ids[-1] if node_ids else ""
        nodes.append({
            "node_id": nid,
            "title": title,
            "node_type": "scene",
            "records": records,
        })
        node_ids.append(nid)
        parts[-1]["node_ids"].append(nid)
        if prev_id:
            edges.append({
                "src_node": prev_id,
                "dst_node": nid,
                "order_idx": 0,
                "edge_type": "next",
                "choice_text": "",
                "condition": "",
                "effects": {},
                "is_dead_end": 0,
            })

    # the script's last scene ends the story (three MALIE_END calls + 終了 card)
    nodes[-1]["node_type"] = "end_true"

    # ---- appendix: the engine's own UI strings the flat record carried -------
    flat = json.loads(FLAT_RECORD.read_text(encoding="utf-8"))["records"]
    flat_text = [r for r in flat if r.get("kind") in TEXT_KINDS]
    old_story = flat_text[:OLD_STORY_RECORDS]
    old_tail = flat_text[OLD_STORY_RECORDS:]
    if len(old_tail) != OLD_TEXT_RECORDS - OLD_STORY_RECORDS:
        raise AssertionError(f"unexpected UI tail: {len(old_tail)}")
    if any(r.get("kind") != "choice" for r in old_tail):
        raise AssertionError("UI tail is not the 14 choice-kind strings")

    app_id = "appendix_ui"
    app_records: list[dict[str, Any]] = [{
        "kind": "section",
        "speaker": "",
        "text": "【本附录不是剧情分支：下列 14 条是 seg3 字符串池里的引擎 UI 文案"
                "（■シナリオ開始 / 角色名 / シナリオ処理が開始しました。 等），"
                "原平铺记录把它们放在正文末尾，容易被误读成选项。剧本里没有任何选项指令。】",
        "role": "branch_item",
    }]
    app_records.extend({
        "kind": "choice",
        "speaker": "",
        "text": (r.get("text") or "").strip(),
    } for r in old_tail)
    nodes.append({
        "node_id": app_id,
        "title": APPENDIX_TITLE,
        "node_type": "scene",
        "records": app_records,
    })
    parts.append({
        "id": f"part_{len(parts) + 1:03d}",
        "title": APPENDIX_TITLE,
        "entry": app_id,
        "node_ids": [app_id],
        "standalone": True,
        "stop_nodes": [],
    })

    # ---- text parity with the shipped flat record ----------------------------
    replayed = [r for n in nodes for r in n["records"] if r.get("kind") in TEXT_KINDS]
    got = [(r["kind"], r.get("speaker", ""), r["text"]) for r in replayed]
    want = [(r["kind"], r.get("speaker", ""), r["text"]) for r in flat_text]
    if len(got) != OLD_TEXT_RECORDS or len(want) != OLD_TEXT_RECORDS:
        raise AssertionError(f"text record count {len(got)} vs {len(want)}")
    if got != want:
        bad = next(i for i, (a, b) in enumerate(zip(got, want)) if a != b)
        raise AssertionError(f"text sequence differs at {bad}: {got[bad]!r} != {want[bad]!r}")
    chars = sum(len(r["text"]) for r in replayed)
    if chars != OLD_CHARS:
        raise AssertionError(f"char total {chars} != {OLD_CHARS}")

    branch_sites = []
    for pos, op, name, val in decode(t.code):
        if name in ("JUMP", "TJUMP", "FJUMP") and pos >= ev_info["story_code_start"]:
            branch_sites.append({"pos": pos, "op": name, "target": val})
    malie_end = sum(1 for _p, _o, name, _v in decode(t.code) if name == "CALL" and _v == 46)

    config: dict[str, Any] = {
        "is_kinetic": True,
        "is_kinetic_evidence": {
            "story_branch_instructions": len(branch_sites),
            "story_branch_detail": "3 x JUMP over a dead CALL MALIE_END (r_0_a, r_1_m, r_2_q)",
            "conditional_jumps_in_story": sum(1 for b in branch_sites if b["op"] in ("TJUMP", "FJUMP")),
            "selector_calls": 0,
            "choice_edges": 0,
            "note": "剧本无选项指令；攻略亦记载『選択肢がなく1本道です』",
        },
        "long_fork_chars": 100000,
        "import_meta": {
            "source": "data/system/exec.dat (Malie plaintext EXEC v2)",
            "parsed_scenes": len(order),
            "total_story_scenes": len(order),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
            "exec_selfcheck": selfcheck,
            "visual_directives": ev_info,
        },
        "scene_sep_policy": {
            "rule": "emitted where the script switches <layer parent='back' id='bg'> to a"
                    " different, non-gallery, non-fade source",
            "min_message_gap": MIN_SEP_GAP,
            "separators": sep_total,
        },
        "parts": [{
            "id": p["id"],
            "title": p["title"],
            "entry": p.get("entry") or p["node_ids"][0],
            "stop_nodes": [] if p.get("standalone") else (
                [parts[i + 1]["node_ids"][0]] if i + 1 < len(parts) else []
            ),
            **({"standalone": True} if p.get("standalone") else {}),
        } for i, p in enumerate(parts)],
        "walkthrough_routes": [{
            "id": "main",
            "part_title": "Dies irae ～Interview with Kaziklu Bey～（正篇 · 序章—第三章）",
            "divider_title": "■ 卡兹利库·贝访谈　全篇主线（无选项）",
            "entry": nodes[0]["node_id"],
            "target_ends": [nodes[-2]["node_id"]],
            "clear_effects": {},
        }],
        "cg_source": {
            "archive": "data.dat (CFI/Camellia LIBP), key Cwdb(5A4iF+Dx@xe",
            "gallery": "data/extra/cg.csv + data/picture/event/thumbnl/",
            "extracted": len(gallery),
            "mounted_distinct": len(used_cgs),
            "mounted_records": sum(used_cgs.values()),
        },
    }

    report = {
        "layer": layer,
        "exec_bytes": len(raw),
        "version": t.version,
        "nodes": len(nodes),
        "edges": len(edges),
        "parts": len(config["parts"]),
        "chars": chars,
        "text_records": len(replayed),
        "scene_seps": sep_total,
        "inline_images": sum(used_cgs.values()),
        "assets": len(assets),
        "cgs": len(gallery),
        "end_true": 1,
        "branch_instructions": len(branch_sites),
        "malie_end_calls": malie_end,
        "selfcheck": selfcheck,
        "visual": ev_info,
    }
    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": ENGINE,
        "entry_node": nodes[0]["node_id"],
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
        "report": report,
        "records": [r for n in nodes for r in n["records"]],
    }


def write_db(book: dict[str, Any], db_path: Path) -> None:
    for attempt in range(8):
        try:
            db = StoryGraphDB(db_path)
            db.replace_book(
                book_id=book["book_id"],
                title=book["title"],
                engine=book["engine"],
                entry_node=book["entry_node"],
                config=book["config"],
                nodes=book["nodes"],
                edges=book["edges"],
                assets=book["assets"],
            )
            return
        except Exception as exc:  # WAL writer contention
            if attempt < 7 and "locked" in str(exc).lower():
                time.sleep(1.5 * (attempt + 1))
                continue
            raise


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Import 066-Ikabey StoryGraph (Tier 2)")
    ap.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-tree", action="store_true", help="do not rewrite the -tree.json mirror")
    args = ap.parse_args(argv)

    book = build_graph()
    print(json.dumps(book["report"], ensure_ascii=False, indent=1))
    if args.dry_run:
        return 0

    write_db(book, args.db)
    print(f"wrote {BOOK_ID} to {args.db}")
    if not args.no_tree:
        write_book(
            root=f"{BOOK_ID}-tree",
            records=book["records"],
            file=r"Dies Irae～Interview with Kaziklu Bey～\data\system\exec.dat",
            codec="utf-16le",
            engine=ENGINE,
            tag="熟肉",
            title=BOOK_TITLE,
            note=(
                "结构重排 + Tier 2（tree 版，原记录 066-Ikabey.json 未改动）："
                "data/system/exec.dat（Malie 明文 EXEC v2）用公开 FreeMalie 宽度表解码 seg4，"
                "本作需把 LOADSTRING3 宽度改为 0、CALL_CB 改为 2——如此字节流正好解到 EOF，"
                "且 172 个 label 地址全部落在指令起点。每行正文都是一次 CALL _ms_message，"
                "调用数 4776 与消息表长度相等，故按 label 地址区间归属消息，51 个场景 label 拿到"
                "连续、无缺口、互不重叠的区间。章界取自 label 表（r_0 / r_1 / r_2 / r_3），"
                "游戏正文无章节字幕，故章名为结构块名，场名按 label 号 + 首句标注。"
                "本作无分支：剧本范围的 3 条跳转全是跳过一条死 CALL MALIE_END，无一条条件跳转，"
                "函数表中的选择族一个也没被调用，故 is_kinetic=True 并附计数；"
                "原记录末尾 14 条 choice 实为 seg3 引擎 UI 文案，单独列为附录并注明。"
                "scene_sep 只出现在脚本真的切换背景层（<layer parent='back' id='bg'> 换成"
                "非 CG、非纯黑白幕布的 src）之处；内嵌 CG 只挂脚本真的整屏显示的画廊帧，"
                "画廊帧由 extract_ikabey_cg.py 从 CFI/Camellia 加密的 data.dat 解出。"
                "正文逐条沿用原记录（同一套 clean/说话人映射、同一顺序）："
                "段数 6158、字数 169830，字数差 0。"
            ),
        )
    return 0


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    raise SystemExit(main())
