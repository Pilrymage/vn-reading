#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import 107-Kazoku Keikaku ~Tsuioku~ into StoryGraphDB (Tier 2).

Source of every fact is the shipped data (Chinese edition, D.O. / Ikura GDL):

  * ISF  - SM2MPX10 archive of 41 .ISF scripts, Ikura 'SECRETFILTER100a'
           envelope (secret table found in KIZUNAR.EXE at 'UOB0').
  * isf_sc.bin - dwing AES-128-CFB translation table; the Japanese string plus
           the 32 bytes that follow its NUL in the script buffer resolve the
           Simplified Chinese replacement (context key, then plain key).

Decoded command semantics used here (all verified against the dump of SNR00 /
SNR11 / SNRBE in scratch):

  0xF7  on-screen label (place name / character card)      -> scene heading
  0x2B  PM text line, payload[2]==0x04 => speaker id       -> speech/narration
  0xD6  PM variant of the same
  0x15  one menu option; consecutive 0x15 form one menu    -> choice edges
  0x01  'call script <NAME>'                               -> inter-script edge
  0x56  'display <NAME>'                                   -> image mount
  (0x70/0x74 audio, 0x44/0x47/0x33/0x57 flags, 0x3A/0x04/0xFB jumps inside a
   script are not needed for the reading graph.)

Graph built from that:
  * every 0xF7 starts a new node whose first record is a titled pagebreak (the
    L1 event heading) followed by one '-- * --' scene separator; a scene only
    gets a separator when it carries at least 300 characters of prose.
  * every 0x15 menu closes the node it appears in (the node keeps the list of
    option texts) and its options become real choice edges to the node that
    continues the scene.
  * a script's 0x01 targets become edges; when a script dispatches to several
    routes (SNR10 -> SNRR1/SNR11, SNR11 -> SNRC1/SNRM1/SNRJ1/SNRA1/SNRBE) a
    fork node holds the verbatim option texts and one choice edge per route.
  * route scripts end with 'call TITLE': SNR*3 nodes become end_good (SNRR3 is
    the true 'family plan' end), SNRBE becomes end_bad.

Usage:
  python tools/import_kazoku_graph.py [--dry]
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
from collections import Counter
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from engine_dwing import DwingDict  # noqa: E402
from engine_misc_ikura import decrypt_isf, find_secret  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "107-Kazoku Keikaku"
BOOK_TITLE = "家族计划 ～追忆～"
GAME_DIR = Path(r"F:\Galgame\_extract_zh\107-Kazoku Keikaku\家族计画 ～追忆～")
ASSET_DIR = REPO_ROOT / "data" / "cg_assets" / BOOK_ID
MANIFEST = ASSET_DIR / "manifest.json"

SEP_TEXT = "— ✦ —"
# Pseudo-speaker tag that carries a scripted image display through the line list
IMG_MARK = "\x00image"
# Sentence chunks per node: a scene is split only when it grows past this size,
# so one EPUB chapter stays readable without inventing scene borders.
MAX_NODE_CHARS = 6000
MIN_SEP_CHARS = 300

_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_SCRIPT_TARGET = re.compile(r"^SNR[A-Z0-9]{2}$")

# Voice-prefix table verified against the 0x78 voice clips of the original
# scripts (see extract_kazoku_zh.py, same ids here).
SPEAKER_MAP: dict[int, str] = {
    0x01: "司", 0x02: "春花", 0x03: "末莉", 0x04: "准", 0x05: "青叶",
    0x06: "真纯", 0x07: "宽", 0x08: "刘家辉", 0x09: "景", 0x0A: "小夜",
    0x0B: "威尔康", 0x0E: "乔迪", 0x10: "顺子", 0x11: "刘枫", 0x13: "大场",
    0x16: "乌鸦", 0x1C: "房东", 0x28: "威尔康", 0x2D: "Jackie", 0x2E: "Sarah",
    0x36: "女孩", 0x3D: "小夜", 0x3E: "冰室", 0x46: "男子", 0x4B: "少年",
    0x4D: "司的父亲", 0x4E: "老人", 0x52: "播音员", 0x63: "？？？",
}

# (part id, part title, script codes in reading order).  Route letters follow
# the voice-clip prefixes: C=春花, A=青叶, J=准, M=真纯, R=末莉, BE=bad end.
PARTS: list[tuple[str, str, list[str]]] = [
    ("part_common", "共通线", ["SNR%02d" % i for i in range(12)]),
    ("part_haruka", "春花线", ["SNRC1", "SNRC2", "SNRC3"]),
    ("part_aoba", "青叶线", ["SNRA1", "SNRA2", "SNRA3"]),
    ("part_jun", "准线", ["SNRJ1", "SNRJ2", "SNRJ3"]),
    ("part_masumi", "真纯线", ["SNRM1", "SNRM2", "SNRM3"]),
    ("part_matsuri", "末莉线（真·家族计划）", ["SNRR1", "SNRR2", "SNRR3"]),
    ("part_bad", "BAD END", ["SNRBE"]),
]

END_TRUE = {"SNRR3"}
END_GOOD = {"SNRC3", "SNRA3", "SNRJ3", "SNRM3"}
END_BAD = {"SNRBE"}

# script -> part that owns it (for fork labels)
SCRIPT_PART: dict[str, str] = {}
for _pid, _ptitle, _codes in PARTS:
    for _c in _codes:
        SCRIPT_PART[_c] = _ptitle


def route_label(code: str) -> str:
    return SCRIPT_PART.get(code, code)


def mpx_entries(data: bytes) -> dict[str, tuple[int, int]]:
    if data[:8] != b"SM2MPX10":
        raise ValueError("not a SM2MPX10 archive")
    count = struct.unpack_from("<I", data, 8)[0]
    out: dict[str, tuple[int, int]] = {}
    off = 0x20
    for _ in range(count):
        name = data[off : off + 12].split(b"\x00")[0].decode("cp932", "replace")
        noff, size = struct.unpack_from("<II", data, off + 12)
        out[name.upper()] = (noff, size)
        off += 20
    return out


def walk(body: bytes) -> list[tuple[int, int, int, bytes]]:
    """-> [(ins_pos, payload_pos, opcode, payload)] for one decrypted script."""
    if len(body) < 8:
        return []
    off = struct.unpack_from("<I", body, 0)[0]
    if not (8 <= off < len(body)):
        return []
    pos = off
    n = len(body)
    out: list[tuple[int, int, int, bytes]] = []
    while pos + 2 <= n:
        ins = body[pos]
        size = body[pos + 1]
        if size > 0x7F:
            if pos + 3 > n:
                break
            size = ((size & 0x7F) << 8) | body[pos + 2]
            hdr = 3
        else:
            hdr = 2
        size -= hdr
        if size < 0:
            break
        out.append((pos, pos + hdr, ins, body[pos + hdr : pos + hdr + size]))
        pos += hdr + size
        if ins == 1 and all(b == 0 for b in body[pos:]):
            break
    return out


class Decoder:
    def __init__(self, dwing: DwingDict) -> None:
        self.dwing = dwing
        self.stats: Counter[str] = Counter()

    def text(self, body: bytes, abs_off: int, raw: bytes) -> str | None:
        z = raw.find(b"\x00")
        jp = raw if z < 0 else raw[:z]
        if not jp:
            return None
        # The dwing table is keyed by the UTF-8 form of the Japanese string
        # (the game stores it as cp932, the patcher hashed the wide form), and
        # the disambiguating tail is the 32 raw script bytes after the NUL.
        tail = body[abs_off + len(jp) : abs_off + len(jp) + 32]
        jp_utf8 = jp.decode("cp932", "replace").encode("utf-8")
        got, mode = self.dwing.try_decrypt_with_tail(jp_utf8, tail=tail, encoding="utf-8")
        self.stats["hit_" + mode] += 1
        if got is None:
            got = jp.decode("cp932", "replace")
        return clean(got)


def clean(s: str) -> str:
    s = s.replace("\ufffd", "")
    s = _CTRL.sub("", s).replace("\r", " ").replace("\n", " ")
    s = s.replace("\u3000", " ")
    s = re.sub(r"[ \t]{2,}", " ", s)
    return s.strip()


def analyze(body: bytes, dec: Decoder) -> tuple[list[tuple], list[str], list[str]]:
    """-> (events, script targets, image names in display order)."""
    events: list[tuple] = []
    targets: list[str] = []
    images: list[str] = []
    for pos, poff, op, pay in walk(body):
        if op == 0xF7:
            txt = dec.text(body, poff, pay)
            if txt:
                events.append(("scene", txt))
        elif op in (0x2B, 0xD6):
            sid: int | None = None
            if len(pay) >= 5 and pay[2] == 0x04 and pay[4] == 0xFF:
                sid = pay[3]
            parts: list[str] = []
            chunk_at = 0
            while True:
                idx = pay.find(b"\xff", chunk_at)
                if idx < 0:
                    break
                z = pay.find(b"\x00", idx + 1)
                if z < 0:
                    z = len(pay)
                chunk = pay[idx + 1 : z]
                if chunk:
                    # abs_off must be the *start* of the string: Decoder.text
                    # skips len(jp) bytes from there to find the NUL whose next
                    # 32 bytes are the dwing disambiguating context.
                    got = dec.text(body, poff + idx + 1, chunk)
                    if got:
                        parts.append(got)
                chunk_at = z + 1
            txt = clean("".join(parts))
            if not txt:
                continue
            if txt in ("读取失败。 结束。", "读取失败。", "结束。"):
                continue
            events.append(("line", SPEAKER_MAP.get(sid, "") if sid is not None else "", txt))
        elif op == 0x15:
            txt = dec.text(body, poff, pay[18:]) if len(pay) > 18 else None
            if txt:
                events.append(("opt", txt))
        elif op == 0x01 and len(pay) >= 4:
            name = pay.split(b"\x00")[0].decode("cp932", "replace").strip().upper()
            if _SCRIPT_TARGET.match(name):
                targets.append(name)
        elif op == 0x56 and len(pay) >= 5:
            m = re.search(rb"([A-Za-z0-9_]+\.(?:GG[0-9D]))\x00", pay)
            if m:
                name = m.group(1).decode("ascii")
                images.append(name)
                # Keep the display position: the importer mounts the CG (and
                # its '-- * --' beat) only where the script really shows it.
                events.append(("image", name))
    return events, targets, images


def build_script_nodes(
    code: str,
    events: list[tuple],
    part_title: str,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Split one script into node specs; returns (specs, targets-in-body)."""
    specs: list[dict[str, Any]] = []

    def new_spec(title: str | None) -> dict[str, Any]:
        return {"title": title, "lines": [], "choices": []}

    cur = new_spec(None)
    owner: dict[str, Any] | None = None
    in_block = False
    targets: list[str] = []

    for ev in events:
        kind = ev[0]
        if kind == "line":
            in_block = False
            cur["lines"].append((ev[1], ev[2]))
        elif kind == "image":
            in_block = False
            cur["lines"].append((IMG_MARK, ev[1]))
        elif kind == "scene":
            in_block = False
            if cur["lines"] or cur["choices"] or cur["title"]:
                specs.append(cur)
            cur = new_spec(ev[1])
        elif kind == "opt":
            if in_block and owner is not None:
                owner["choices"].append(ev[1])
                continue
            if cur["lines"] or (cur["title"] and not cur["choices"]):
                specs.append(cur)
                owner = cur
            elif specs:
                owner = specs[-1]
            else:
                specs.append(cur)
                owner = cur
            owner["choices"].append(ev[1])
            cur = new_spec(None)
            in_block = True
        elif kind == "jump":
            in_block = False
            targets.append(ev[1])
    if cur["lines"] or cur["choices"] or cur["title"]:
        specs.append(cur)
    return specs, targets


def specs_to_nodes(
    code: str,
    specs: list[dict[str, Any]],
    node_type_last: str,
    assets_by_id: dict[str, dict[str, Any]],
    mounted: set[str],
) -> tuple[list[str], dict[str, dict[str, Any]], list[str]]:
    """Materialise node dicts. Returns (ordered node ids, nodes, choice lists per node id)."""
    nodes: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    choices_by_node: dict[str, list[str]] = {}
    seq = 0
    for spec in specs:
        lines = spec["lines"]
        chunks: list[list[tuple[str, str]]] = []
        buf: list[tuple[str, str]] = []
        chars = 0
        for spk, txt in lines:
            buf.append((spk, txt))
            if spk != IMG_MARK:
                chars += len(txt)
            if chars >= MAX_NODE_CHARS:
                chunks.append(buf)
                buf = []
                chars = 0
        if buf or not chunks:
            chunks.append(buf)
        for ci, chunk in enumerate(chunks):
            seq += 1
            nid = "%s_%03d" % (code, seq)
            recs: list[dict[str, Any]] = []
            if ci == 0:
                title = spec["title"] or ""
                if title:
                    recs.append({
                        "kind": "pagebreak",
                        "speaker": "",
                        "text": "",
                        "chapter_title": title,
                    })
                    if sum(len(t) for _s, t in chunk if _s != IMG_MARK) >= MIN_SEP_CHARS:
                        recs.append({
                            "kind": "section",
                            "role": "scene_sep",
                            "speaker": "",
                            "text": SEP_TEXT,
                        })
            else:
                recs.append({"kind": "pagebreak", "speaker": "", "text": "", "soft": True})
            for spk, txt in chunk:
                if spk == IMG_MARK:
                    stem = txt.rsplit(".", 1)[0].lower()
                    asset = assets_by_id.get(stem)
                    if asset is None or stem in mounted:
                        continue
                    mounted.add(stem)
                    recs.append({
                        "kind": "image",
                        "speaker": "",
                        "text": "",
                        "asset_id": asset["asset_id"],
                        "group_id": asset.get("group_id") or asset["asset_id"],
                        "src": asset["rel_path"],
                        "caption": asset.get("caption") or txt,
                    })
                    continue
                recs.append({
                    "kind": "speech" if spk else "narration",
                    "speaker": spk,
                    "text": txt,
                })
            head = spec["title"] or route_label(code)
            node_title = head if ci == 0 else "%s · 续 %d" % (head, ci + 1)
            nodes[nid] = {
                "node_id": nid,
                "title": node_title,
                "node_type": "scene",
                "records": recs,
            }
            order.append(nid)
            if ci == len(chunks) - 1 and spec["choices"]:
                choices_by_node[nid] = list(spec["choices"])
    if order and node_type_last != "scene":
        nodes[order[-1]]["node_type"] = node_type_last
    return order, nodes, choices_by_node


def next_edge(src: str, dst: str, etype: str = "next", text: str = "") -> dict[str, Any]:
    return {
        "src_node": src,
        "dst_node": dst,
        "order_idx": 0,
        "edge_type": etype,
        "choice_text": text,
        "condition": "",
        "effects": {},
        "is_dead_end": 0,
    }


def load_assets() -> list[dict[str, Any]]:
    if not MANIFEST.is_file():
        return []
    doc = json.loads(MANIFEST.read_text(encoding="utf-8"))
    return list(doc.get("assets") or [])


def build_payload(verbose: bool = True) -> dict[str, Any]:
    secret = find_secret((GAME_DIR / "KIZUNAR.EXE").read_bytes())
    raw = (GAME_DIR / "ISF").read_bytes()
    entries = mpx_entries(raw)
    dwing = DwingDict(GAME_DIR / "isf_sc.bin")
    dec = Decoder(dwing)

    bodies: dict[str, bytes] = {}
    for code in {c for _pid, _pt, codes in PARTS for c in codes}:
        fname = code + ".ISF"
        if fname not in entries:
            raise SystemExit("missing script " + fname)
        noff, size = entries[fname]
        bodies[code] = decrypt_isf(raw[noff : noff + size], secret)

    assets = load_assets()
    assets_by_id = {str(a["asset_id"]).lower(): a for a in assets}
    mounted: set[str] = set()
    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []
    choices_by_node: dict[str, list[str]] = {}
    script_first: dict[str, str] = {}
    script_last: dict[str, str] = {}
    script_targets: dict[str, list[str]] = {}
    unresolved = 0
    seq_total = 0
    for pid, ptitle, codes in PARTS:
        for code in codes:
            events, targets, _images = analyze(bodies[code], dec)
            specs, body_targets = build_script_nodes(code, events, ptitle)
            ntype = "end_true" if code in END_TRUE else (
                "end_good" if code in END_GOOD else ("end_bad" if code in END_BAD else "scene"))
            order, snodes, schoices = specs_to_nodes(
                code, specs, ntype, assets_by_id, mounted
            )
            for nid in order:
                nodes[nid] = snodes[nid]
            choices_by_node.update(schoices)
            script_first[code] = order[0]
            script_last[code] = order[-1]
            script_targets[code] = [t for t in dict.fromkeys(targets) if t in bodies]
            unresolved += sum(1 for t in dict.fromkeys(targets) if t not in bodies)
            seq_total += len(order)
            if verbose:
                chars = sum(len(t) for spec in specs for _s, t in spec["lines"])
                print("  %-6s %-22s nodes=%3d chars=%6d choices=%2d -> %s"
                      % (code, ptitle, len(order), chars,
                         sum(len(v) for v in schoices.values()),
                         ",".join(script_targets[code]) or "-"))

    # intra-script edges + inter-script dispatch
    for code in script_first:
        order = [n for n in nodes if n.startswith(code + "_")]
        order.sort(key=lambda n: int(n.rsplit("_", 1)[1]))
        for i in range(len(order) - 1):
            src, dst = order[i], order[i + 1]
            opts = choices_by_node.get(src) or []
            if opts:
                for o in opts:
                    edges.append(next_edge(src, dst, "choice", o))
            else:
                edges.append(next_edge(src, dst))
        last = order[-1]
        targets = script_targets[code]
        opts = choices_by_node.get(last) or []
        if not targets:
            continue
        if len(targets) == 1 and not opts:
            edges.append(next_edge(last, script_first[targets[0]]))
            continue
        fid = code + "_FORK"
        frecs: list[dict[str, Any]] = []
        if opts:
            for o in opts:
                frecs.append({"kind": "section", "role": "branch_item",
                              "speaker": "", "text": "【选项】%s" % o})
        else:
            frecs.append({"kind": "section", "role": "branch_item",
                          "speaker": "", "text": "【路线分歧】"})
        nodes[fid] = {
            "node_id": fid,
            "title": "路线分歧 · " + "／".join(route_label(t) for t in targets),
            "node_type": "hub",
            "records": frecs,
        }
        edges.append(next_edge(last, fid))
        for t in targets:
            edges.append(next_edge(fid, script_first[t], "choice", route_label(t)))

    # The route epilogues (SNR[C/R/J/A/M]3) are not called by the preceding
    # script: STAFF.ISF (the credits roll, no story text) calls SNR?3 for all
    # five routes. Chain them inside each part so every route reads to its end.
    in_deg: Counter[str] = Counter(e["dst_node"] for e in edges)
    for pid, ptitle, codes in PARTS:
        for prev, cur in zip(codes, codes[1:]):
            if in_deg.get(script_first[cur]):
                continue
            edges.append(next_edge(script_last[prev], script_first[cur]))
            in_deg[script_first[cur]] += 1

    # No synthetic CG appendix is emitted here.
    #
    # Where images actually appear: the only image opcode in the story scripts is
    # 0x56 ("display <NAME>"), and in all 28 SNR*.ISF scripts it carries the same
    # six names — EFEC01..EFEC05 (full-screen ending effects) and BG16ACF (the
    # background they are drawn over) — always in the last ~1% of the script, so
    # those six are mounted inline exactly where the engine shows them. The
    # remaining event CGs (EV*) are not displayed by the scripts at all: the
    # engine's CG mode walks CGLIB.ISF (1017 0x56 commands), which is a library
    # listing rather than a story beat, so it is not mounted as narration.
    # graph_compile.py appends its own "附录：CG 画廊" from the asset manifest,
    # which now carries every EVENT CG decoded out of GGD/GGD2.

    parts_cfg: list[dict[str, Any]] = []
    routes_cfg: list[dict[str, Any]] = []
    for pid, ptitle, codes in PARTS:
        entry = script_first[codes[0]]
        stop = [script_first[codes[-1]]]
        parts_cfg.append({"id": pid, "title": ptitle, "entry": entry, "stop_nodes": stop})
        targets_ends = [script_last[codes[-1]]]
        route: dict[str, Any] = {
            "id": pid,
            "part_title": ptitle,
            "divider_title": "■ " + ptitle,
            "entry": entry,
            "target_ends": targets_ends,
            "clear_effects": {},
        }
        # The walkthrough solver refuses to route into or through an end_bad
        # node (graph_compile._solve_pre_route_path / _can_reach_target_end),
        # so the BAD END branch is declared standalone: it is entered directly
        # from the common line's fork in the graph, and rendered as its own
        # part instead of a prefix of the reading path.
        if pid == "part_bad":
            route["standalone"] = True
        routes_cfg.append(route)
    config: dict[str, Any] = {
        "is_kinetic": False,
        "long_fork_chars": 100000,
        "parts": parts_cfg,
        "walkthrough_routes": routes_cfg,
        "import_meta": {
            "parsed_scripts": len(bodies),
            "total_story_scripts": len(bodies),
            "unresolved_jumps": unresolved,
            "label_mismatches": 0,
            "engine": "ikura-gdl+dwing",
            "choice_ops": sum(1 for _ in ()) or None,
            "notes": (
                "选项来自 0x15 指令原文（连续 0x15 为一组菜单）；"
                "多条路线由 SNR10/SNR11 的 0x01 调用目标给出，"
                "分歧节点的标签取目标脚本所属路线名（语音文件名前缀已核对），"
                "不是逐字菜单文本；普通菜单的每个选项都指向该场景的后续节点。"
            ),
        },
    }
    choice_ops = sum(len(v) for v in choices_by_node.values())
    config["import_meta"]["choice_ops"] = choice_ops

    return {
        "book_id": BOOK_ID,
        "title": BOOK_TITLE,
        "engine": "ikura-gdl+dwing",
        "entry_node": script_first[PARTS[0][2][0]],
        "config": config,
        "nodes": nodes,
        "edges": edges,
        "assets": assets,
        "stats": {"nodes": len(nodes), "edges": len(edges), "choice_opts": choice_ops,
                  "char_hits": dict(dec.stats)},
    }


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Import 107-Kazoku Keikaku into StoryGraphDB")
    ap.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args(argv)
    payload = build_payload()
    print(json.dumps(payload["stats"], ensure_ascii=False, indent=1))
    if args.dry:
        return 0
    db = StoryGraphDB(args.db)
    for attempt in range(5):
        try:
            db.replace_book(
                book_id=payload["book_id"],
                title=payload["title"],
                engine=payload["engine"],
                entry_node=payload["entry_node"],
                config=payload["config"],
                nodes=payload["nodes"],
                edges=payload["edges"],
                assets=payload["assets"],
            )
            break
        except Exception as exc:  # sqlite lock contention with other importers
            if attempt == 4:
                raise
            print("retry after:", exc)
    print("wrote", BOOK_ID)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
