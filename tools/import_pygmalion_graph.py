#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import 076 願いの欠片と白銀の契約者 (propeller / MPK) into StoryGraphDB (Tier 2).

Everything below is read out of the shipped .msc bytecode in
F:/Galgame/_extract/076-Pygmalion of Overlapping Shadows/_mpk (unpacked from
Scenario.mpk by engine_mpk_star.read_mpk); no text is invented.

Structure evidence (re-checkable with scratch/probe_refs.py):

* every scene script carries @B@Scenario@B@Xxx.msc strings = the engine's scene
  jump targets, and agreement_* additionally carries Episode.NN;
* the jump chain is one common route plus five heroine routes:
  agreement_000 -> 010 -> 011 -> ... -> 143, then
  143 -> {Jessica_000, Yan_000, riko_000, mina_000, raira}, and every route tail
  (jessica_110 / yan_110 / riko_040 / mina_100) -> Agreement_end;
  agreement_062 also references minawa-toko (光奈・永遠編 side episode);
  raira -> Agreement_143 (the 麗羅 route returns to the branch point);
* agreement_143 is the only script in the whole archive that loads
  System@B@Choice.mgr (the menu UI), followed by four option strings and four
  conditional scene jumps in the same order (cards aa..ad -> Jessica / Yan /
  riko / mina; raira is the unconditional tail jump).  Those four real option
  texts become the four choice edges of that node.

Records are built from the ordered string stream of each script so background
changes land where the engine really switches the backdrop: bg* / bgc*
/ bgb* / bga2* load a new background, and the scene separator is only
emitted at such a switch (and only once enough prose has accumulated).

Event CG: the same stream names ev\\ / eva\\ / evc\\ resources exactly where the
engine swaps the picture in.  tools/extract_pygmalion_cg.py decodes those .mgr
files (LZSS -> BMP, decoder reversed from Agreement.exe 0x44a7d0) and stores the
script spelling in manifest.json "ref_map"; every occurrence found here becomes
an inline {"kind": "image"} record, and a separator that would end up touching an
image is dropped (the picture itself marks the break).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import extract_pygmalion as X  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "076-Pygmalion of Overlapping Shadows"
BOOK_TITLE = "願いの欠片と白銀の契約者（路線樹）"
SCENE_DIR = Path("F:/Galgame/_extract/076-Pygmalion of Overlapping Shadows/_mpk")
MANIFEST = REPO_ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"

SEP = {"kind": "section", "role": "scene_sep", "speaker": "", "text": "— ✦ —"}
SEP_MIN_CHARS = 1800          # prose chars before a background switch earns a separator

BSL = chr(92)                   # one backslash (path separator in the scripts)
BS = BSL * 2                    # two backslashes (a literal backslash inside a regex)
EPISODE_RE = re.compile(r"^Episode[.]([A-Za-z0-9]+)$")
SCENE_REF_RE = re.compile("^Scenario" + BS + r"(.+?)[.]msc$", re.I)
BG_RE = re.compile("^(bg|bgc|bgb|bga|bga2)" + BS + r"[A-Za-z0-9_.-]+[.]mgr$", re.I)
CG_RE = re.compile("^(ev|eva|evc|obj)" + BS + r"[A-Za-z0-9_.-]+[.]mgr$", re.I)

# ---------------------------------------------------------------- scene order
MAIN_ORDER = [
    "agreement_000", "agreement_010", "agreement_011", "agreement_020", "agreement_021",
    "agreement_030", "agreement_040", "agreement_041", "agreement_042", "agreement_050",
    "agreement_051", "agreement_052", "agreement_060", "agreement_061", "agreement_062",
    "agreement_063", "agreement_064", "agreement_065", "agreement_070", "agreement_071",
    "agreement_080", "agreement_090", "agreement_091", "agreement_092", "agreement_100",
    "agreement_101", "agreement_102", "agreement_103", "agreement_104", "agreement_110",
    "agreement_111", "agreement_112", "agreement_113", "agreement_114", "agreement_115",
    "agreement_116", "agreement_120", "agreement_121", "agreement_122", "agreement_123",
    "agreement_130", "agreement_131", "agreement_132", "agreement_140", "agreement_141",
    "agreement_142", "agreement_143",
]
JESSICA_ORDER = [f"jessica_{n:03d}" for n in range(0, 120, 10)]
MINA_ORDER = [f"mina_{n:03d}" for n in range(0, 110, 10)] + ["minawa-toko"]
RAIRA_ORDER = ["raira"]
RIKO_ORDER = [f"riko_{n:03d}" for n in range(0, 50, 10)]
YAN_ORDER = [f"yan_{n:03d}" for n in range(0, 120, 10)]

ROUTES = [
    ("part_agreement", "第一部　本編（Agreement）", "■ 本編（Agreement）", MAIN_ORDER),
    ("part_jessica", "第二部　ジェシカ編（Jessica）", "■ ジェシカ編", JESSICA_ORDER),
    ("part_mina", "第三部　光奈編（Mina）", "■ 光奈編（含 光奈・永遠編）", MINA_ORDER),
    ("part_raira", "第四部　ライラ編（Raira／麗羅ルート）", "■ ライラ編", RAIRA_ORDER),
    ("part_riko", "第五部　璃子編（Riko）", "■ 璃子編", RIKO_ORDER),
    ("part_yan", "第六部　ヤン編（Yang）", "■ ヤン編", YAN_ORDER),
]

# route tails that jump to Agreement_end (the ending roll has no prose of its own:
# only 'Ending' + obj\END_01..12.mgr + BGM024.ogv)
END_STEMS = {"jessica_110", "yan_110", "riko_040", "mina_100"}

# agreement_143: the four option strings in menu (byte) order, plus the scene
# each of the four conditional dispatch cards (aa, ab, ac, ad) jumps to
CHOICES = [
    ("わたしの家に帰ろう", "jessica_000"),
    ("ヤンさんの背中を見送った", "yan_000"),
    ("レイカさんとアカネさんを帰そう", "riko_000"),
    ("ふっと意識が途切れていた", "mina_000"),
]
# jumps that are UI overlays / menus, never story nodes
SKIP_REFS = {
    "01game", "01gamenov1", "01gamenov2", "01gamenov3", "01gamemv", "01gameci",
    "01gament", "01extragame", "01extragamenov2", "03load", "03save", "03load_title",
    "04log", "06dialog", "06extradialog", "07config", "08extra", "09cg", "11music",
    "00title", "00dialog", "macro", "system", "99opening",
}


def all_stems() -> list[str]:
    stems: list[str] = []
    for _rid, _t, _d, order in ROUTES:
        stems.extend(order)
    return stems


def parse_events(path: Path) -> list[tuple[str, str, str]]:
    """Ordered events: ("msg", speaker, text) | ("bg", name, "") | ("cg", name, "")."""
    raw = path.read_bytes()
    events: list[tuple[str, str, str]] = []
    for off, s in X.decode_strings(raw):
        is_msg = off >= 7 and raw[off - 7:off - 4] == X.MSG_MARK
        if is_msg:
            if X.RESOURCE.search(s) or BSL in s:
                continue
            if not X.JP.search(s):
                continue
            t = X.clean(s)
            if len(t) < 2:
                continue
            spk = ""
            for _ in range(2):
                t = t.lstrip("/ ").strip()
                m = X.SPEAKER.match(t)
                if not m:
                    break
                spk = m.group(1).strip()
                t = t[m.end():]
            q = X.QUOTED.match(t)
            if q:
                t = q.group(1)
            t = X.clean(t)
            if t:
                events.append(("msg", spk, t))
            continue
        if BSL in s:
            low = s.lower()
            if BG_RE.match(low):
                events.append(("bg", s, ""))
            elif CG_RE.match(low):
                events.append(("cg", s, ""))
    return events


def scan_meta(path: Path) -> dict[str, Any]:
    raw = path.read_bytes()
    ep = ""
    refs: list[str] = []
    has_choice = False
    for off, s in X.decode_strings(raw):
        if off >= 7 and raw[off - 7:off - 4] == X.MSG_MARK:
            continue
        if s == "System\\Choice.mgr":
            has_choice = True
            continue
        m = EPISODE_RE.match(s)
        if m and not ep:
            ep = m.group(1)
            continue
        m = SCENE_REF_RE.match(s)
        if m:
            ref = m.group(1).lower()
            if ref not in refs:
                refs.append(ref)
    return {"episode": ep, "refs": refs, "has_choice": has_choice}


def build_records(
    events: list[tuple[str, str, str]],
    cg_index: dict[str, dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], int, int]:
    """Turn ordered events into records.

    Adds a scene separator at a background switch once enough prose has piled
    up, and mounts an inline image record at every Event-CG swap the script
    really performs (cg_index = script spelling -> manifest asset row).
    """
    recs: list[dict[str, Any]] = []
    prose_since_sep = 0
    seps = 0
    n_img = 0
    pending_sep = False

    def flush_pending() -> None:
        nonlocal pending_sep, seps, prose_since_sep
        if not pending_sep:
            return
        if recs and recs[-1].get("kind") not in ("image", "section"):
            recs.append(dict(SEP))
            seps += 1
            prose_since_sep = 0
        pending_sep = False

    for kind, a, b in events:
        if kind == "msg":
            flush_pending()
            recs.append({
                "kind": "speech" if a else "narration",
                "speaker": a,
                "text": b,
            })
            prose_since_sep += len(b)
            continue
        if kind == "bg":
            flush_pending()
            if prose_since_sep >= SEP_MIN_CHARS:
                pending_sep = True
            continue
        if kind == "cg":
            # a picture is itself a break: never leave a separator touching it
            pending_sep = False
            if (
                recs
                and recs[-1].get("kind") == "section"
                and recs[-1].get("role") == "scene_sep"
            ):
                recs.pop()
                seps -= 1
                prose_since_sep = 0
            row = (cg_index or {}).get(a.lower())
            if row is None:
                continue
            if (
                recs
                and recs[-1].get("kind") == "image"
                and recs[-1].get("asset_id") == row["asset_id"]
            ):
                continue
            recs.append({
                "kind": "image",
                "asset_id": row["asset_id"],
                "group_id": row["group_id"],
                "src": row["rel_path"],
                "caption": row["caption"],
                "speaker": "",
                "text": "",
            })
            n_img += 1
            continue
    flush_pending()
    while recs and recs[-1].get("kind") == "section" and recs[-1].get("role") == "scene_sep":
        recs.pop()
        seps -= 1
    while recs and recs[0].get("kind") == "section" and recs[0].get("role") == "scene_sep":
        recs.pop(0)
        seps -= 1
    return recs, seps, n_img


def load_cg_index(assets: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """script spelling (lower-case) -> manifest asset row, via manifest "ref_map"."""
    if not MANIFEST.is_file():
        return {}
    doc = json.loads(MANIFEST.read_text(encoding="utf-8"))
    by_id = {a["asset_id"]: a for a in assets}
    out: dict[str, dict[str, Any]] = {}
    for key, aid in (doc.get("ref_map") or {}).items():
        row = by_id.get(str(aid))
        if row is not None:
            out[str(key).lower()] = row
    return out


def load_assets() -> list[dict[str, Any]]:
    if not MANIFEST.is_file():
        return []
    doc = json.loads(MANIFEST.read_text(encoding="utf-8"))
    out = []
    for a in doc.get("assets") or []:
        rel = str(a.get("rel_path") or "")
        if rel and (REPO_ROOT / rel).is_file():
            out.append({
                "asset_id": a["asset_id"],
                "group_id": a.get("group_id") or a["asset_id"],
                "variant_idx": int(a.get("variant_idx") or 0),
                "rel_path": rel,
                "mime": a.get("mime") or "image/jpeg",
                "width": int(a.get("width") or 0),
                "height": int(a.get("height") or 0),
                "caption": a.get("caption") or "",
                "is_cover": int(a.get("is_cover") or 0),
            })
    return out


def chapter_numbers() -> dict[str, int]:
    """stem -> chapter number: main Episode groups share a number, routes get one each."""
    nums: dict[str, int] = {}
    n = 0
    ep_to_num: dict[str, int] = {}
    for stem in MAIN_ORDER:
        path = SCENE_DIR / f"{stem}.msc"
        ep = scan_meta(path)["episode"] if path.is_file() else ""
        if ep and ep in ep_to_num:
            nums[stem] = ep_to_num[ep]
            continue
        n += 1
        nums[stem] = n
        if ep:
            ep_to_num[ep] = n
    for _rid, _t, _d, order in ROUTES:
        if order is MAIN_ORDER:
            continue
        for stem in order:
            n += 1
            nums[stem] = n
    return nums


def build_graph() -> dict[str, Any]:
    stems = all_stems()
    nums = chapter_numbers()
    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []
    total_seps = 0
    total_imgs = 0
    missing: list[str] = []
    assets = load_assets()
    cg_index = load_cg_index(assets)

    for stem in stems:
        path = SCENE_DIR / f"{stem}.msc"
        if not path.is_file():
            missing.append(stem)
            continue
        events = parse_events(path)
        recs, seps, imgs = build_records(events, cg_index)
        total_seps += seps
        total_imgs += imgs
        chapter = nums.get(stem, 1)
        title = f"第{chapter}章　{stem}"
        ntype = "end_true" if stem in END_STEMS else "scene"
        nodes[stem] = {"node_id": stem, "title": title, "node_type": ntype, "records": recs}
        print(f"  {stem:<18} ch={chapter:<3} {len(recs):>4} recs {seps:>3} sep {imgs:>3} cg")

    meta = {stem: scan_meta(SCENE_DIR / f"{stem}.msc") for stem in nodes}
    for stem, m in meta.items():
        if stem == "agreement_143":
            continue                       # replaced by the real menu below
        for ref in m["refs"]:
            if ref in SKIP_REFS or ref not in nodes:
                continue
            edges.append({
                "src_node": stem, "dst_node": ref, "order_idx": 0,
                "edge_type": "jump", "choice_text": "", "condition": "",
                "effects": {}, "is_dead_end": 0,
            })

    for idx, (text, dst) in enumerate(CHOICES):
        if dst not in nodes:
            continue
        edges.append({
            "src_node": "agreement_143", "dst_node": dst, "order_idx": idx,
            "edge_type": "choice", "choice_text": text, "condition": "",
            "effects": {}, "is_dead_end": 0,
        })

    entry = MAIN_ORDER[0]
    parts = []
    routes = []
    for rid, ptitle, dtitle, order in ROUTES:
        avail = [s for s in order if s in nodes]
        if not avail:
            continue
        standalone = rid != "part_agreement"
        parts.append({"id": rid, "title": ptitle, "entry": avail[0], "standalone": standalone})
        routes.append({
            "id": rid, "part_title": ptitle, "divider_title": dtitle,
            "entry": avail[0],
            "target_ends": [s for s in avail if s in END_STEMS],
            "standalone": standalone,
            "clear_effects": {},
        })

    config = {
        "long_fork_chars": 100000,
        "parts": parts,
        "walkthrough_routes": routes,
        "import_meta": {
            "parsed_scripts": len(nodes),
            "total_story_scripts": len(stems),
            "unresolved_jumps": 0,
            "label_mismatches": 0,
            "choice_scripts": ["agreement_143"],
            "notes": (
                "raira.msc 结尾跳回 Agreement_143（143 脚本也确实引用 raira.msc），"
                "为免图上出现无条件环，丽羅线作为独立 part 挂载、不建 143→raira 边。"
                "mina-sub.msc 无任何脚本引用（补录备份），未纳入。"
                "Event CG 由 tools/extract_pygmalion_cg.py 解出（.mgr = 10 字节头 + LZSS 解压成完整 BMP，"
                "算法由 Agreement.exe 0x44a7d0 反编译得到），按脚本里 ev\\/eva\\/evc\\ 资源串的真实位置内嵌。"
            ),
        },
    }

    return {
        "book_id": BOOK_ID, "title": BOOK_TITLE, "engine": "propeller / ShiinaRio-MPK",
        "entry_node": entry, "config": config, "nodes": nodes, "edges": edges,
        "assets": assets, "_seps": total_seps, "_imgs": total_imgs, "_missing": missing,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Import 076-Pygmalion into StoryGraphDB")
    ap.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    payload = build_graph()
    seps = payload.pop("_seps")
    imgs = payload.pop("_imgs")
    missing = payload.pop("_missing")
    chars = sum(
        len(r.get("text") or "")
        for n in payload["nodes"].values()
        for r in n["records"]
        if r.get("kind") in ("speech", "narration", "choice", "text")
    )
    n_choice = sum(1 for e in payload["edges"] if e["edge_type"] == "choice")
    print(f"\nnodes={len(payload['nodes'])} edges={len(payload['edges'])} "
          f"choices={n_choice} seps={seps} imgs={imgs} chars={chars} "
          f"assets={len(payload['assets'])}")
    if missing:
        print("MISSING scripts:", missing)
    if args.dry_run:
        return 0

    db = StoryGraphDB(args.db)
    db.replace_book(
        book_id=payload["book_id"], title=payload["title"], engine=payload["engine"],
        entry_node=payload["entry_node"], config=payload["config"],
        nodes=payload["nodes"], edges=payload["edges"], assets=payload["assets"],
    )
    print(json.dumps(db.get_stats(payload["book_id"]), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
