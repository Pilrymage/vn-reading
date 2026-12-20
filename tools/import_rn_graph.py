#!/usr/bin/env python3
"""Import 036-Robotics;Notes StoryGraph (Tier 2) from script.cpk + bg.cpk + F:\\sc3work\\036\\msb."""

from __future__ import annotations

import json
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from engine_cpk import Cpk, UtfTable  # noqa: E402
from engine_mpk import _expr_end  # noqa: E402
from extract_sc3_rn import FONT, FontTable, MSB_DIR, fix_text, parse_msb  # noqa: E402
from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

BOOK_ID = "036-Robotics;Notes"
GAME_DIR = Path(r"F:\Galgame\_extract\036-Robotics;Notes\ROBOTICS;NOTES ELITE")
MANIFEST_PATH = ROOT / "data" / "cg_assets" / BOOK_ID / "manifest.json"
SCENE_SEP = {"kind": "section", "speaker": "", "role": "scene_sep", "text": "— ✦ —"}

_DISALLOWED_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]")

# Deluoode Map Search scripts: script_stem -> (question_prompt, wrong_labels_range, correct_label)
DELUOODE_SCRIPTS = {
    "RN05_16A": ("Deluoode 地圖檢索：前往尋找千座岩屋的線索", range(4, 11), 12),
    "RN06_14A": ("Deluoode 地圖檢索：前往種子島太空中心", range(3, 8), 9),
    "RN07_06A": ("Deluoode 地圖檢索：在學校內尋找相關人物", range(4, 10), 11),
    "RN08_12A": ("Deluoode 地圖檢索：前往雄龍雌龍之岩", range(4, 8), 9),
    "RN09_09A": ("Deluoode 地圖檢索：前往最終目的地門倉岬", range(4, 16), 17),
}

PHASE_HEADERS = {
    "RN01_00A": "第 1 章　ＰＨＡＳＥ01（共通）",
    "RN02_01A": "第 2 章　ＰＨＡＳＥ02（共通）",
    "RN03_01I": "第 3 章　ＰＨＡＳＥ03（共通）",
    "RN04_02A": "第 4 章　ＰＨＡＳＥ04（共通）",
    "RN05_01A": "第 5 章　ＰＨＡＳＥ05（綯線）",
    "RN06_01I": "第 6 章　ＰＨＡＳＥ06（淳和線）",
    "RN07_01I": "第 7 章　ＰＨＡＳＥ07（芙勞線）",
    "RN08_01I": "第 8 章　ＰＨＡＳＥ08（愛理線）",
    "RN09_01I": "第 9 章　ＰＨＡＳＥ09（真相篇）",
    "RN10_01A": "第 10 章　ＰＨＡＳＥ10（覺醒）",
    "RN11_01I": "第 11 章　ＰＨＡＳＥ11（決意）",
    "RN12_01A": "第 12 章　ＰＨＡＳＥ12（真結局）",
}


def clean_text(s: str) -> str:
    s = fix_text(s)
    s = _DISALLOWED_CTRL_RE.sub("", s)
    s = re.sub(r"[ \t]+", " ", s)
    return s.strip()


def load_bg_id_map() -> dict[int, str]:
    with (GAME_DIR / "bg.cpk").open("rb") as fp:
        hdr = fp.read(0x800)
        _, _, tbl_sz = struct.unpack_from("<4sIQ", hdr, 0)
        toc_off = UtfTable(hdr[0x10 : 0x10 + tbl_sz]).rows[0]["TocOffset"]
        fp.seek(toc_off)
        _, _, tsz = struct.unpack_from("<4sIQ", fp.read(0x10), 0)
        rows = UtfTable(fp.read(tsz)).rows
    return {int(r["ID"]): str(r["FileName"]) for r in rows}


def eval_sc3_int(buf: bytes, pos: int) -> int | None:
    b = buf[pos]
    if 0x80 <= b <= 0x9F:
        return b - 0x80
    if 0xA0 <= b <= 0xAF:
        return ((b & 0x0F) << 8) | buf[pos + 1]
    if 0xC0 <= b <= 0xCF:
        return ((b & 0x0F) << 16) | buf[pos + 1] | (buf[pos + 2] << 8)
    return None


def mid_via_expr(buf: bytes, p: int, end: int) -> int | None:
    cur = p + 5
    last = cur
    while cur < end - 1:
        last = cur
        cur = _expr_end(buf, cur)
    if last >= end:
        return None
    return eval_sc3_int(buf, last)


def extract_label_events(
    scx_buf: bytes,
    id2rec: dict[int, dict],
    bg_by_id: dict[int, str],
    assets_by_id: dict[str, dict],
) -> list[list[tuple[int, str, object]]]:
    """Return per-label ordered list of (byte_offset, kind, payload)."""
    _, so, _ = struct.unpack_from("<III", scx_buf, 0)
    lbl0 = struct.unpack_from("<I", scx_buf, 12)[0]
    nl = (lbl0 - 12) // 4
    lbls = list(struct.unpack_from(f"<{nl}I", scx_buf, 12))

    per_lbl: list[list[tuple[int, str, object]]] = []
    for li in range(nl):
        s = lbls[li]
        e = lbls[li + 1] if li + 1 < nl else so
        ch = scx_buf[s:e]
        ev: list[tuple[int, str, object]] = []

        # 1) 3D scene BG change: var[0x2b]
        p = 0
        while True:
            idx = ch.find(b"\xfe\x28\x0a\xa0\x2b\x14\x14\x00", p)
            if idx < 0:
                break
            v = eval_sc3_int(ch, idx + 8)
            if v is not None and v > 0:
                ev.append((idx, "bg", str(v)))
            p = idx + 8

        # 2) Event CG display: var[0x28] followed by CallFar(6, 0x133/0x11f)
        p = 0
        while True:
            idx = ch.find(b"\xfe\x28\x0a\xa0\x28\x14\x14\x00", p)
            if idx < 0:
                break
            v = eval_sc3_int(ch, idx + 8)
            cf = ch.find(b"\x00\x0d\x86\x00\x00", idx + 8, idx + 28)
            fn = struct.unpack_from("<H", ch, cf + 5)[0] if cf >= 0 else -1
            if fn in (0x133, 0x11F) and v is not None and 2 <= v <= 229:
                nm = bg_by_id.get(v, "")
                stem = Path(nm).stem
                if stem in assets_by_id:
                    ev.append((idx, "img", stem))
            p = idx + 8

        # 3) Dialogue / Narration: 01 0b 01 0c ... <mid> 01 0d
        p = 0
        while True:
            idx = ch.find(b"\x01\x0b\x01\x0c", p)
            if idx < 0:
                break
            end = ch.find(b"\x01\x0d", idx + 5, idx + 48)
            if end > idx + 5:
                mid = mid_via_expr(ch, idx, end)
                if mid in id2rec:
                    r = id2rec[mid]
                    txt = clean_text(r.get("text", ""))
                    spk = clean_text(r.get("speaker", ""))
                    if txt:
                        rec = (
                            {"kind": "speech", "speaker": spk, "text": txt}
                            if spk
                            else {"kind": "narration", "speaker": "", "text": txt}
                        )
                        ev.append((idx, "rec", rec))
                p = end + 2
            else:
                p = idx + 4

        ev.sort(key=lambda x: x[0])
        per_lbl.append(ev)
    return per_lbl


def events_to_records(
    events: list[tuple[int, str, object]],
    assets_by_id: dict[str, dict],
    last_bg: str | None = None,
) -> tuple[list[dict], str | None]:
    raw_items: list[tuple[str, object]] = []
    cur_bg = last_bg
    last_img = None

    for _, kind, val in events:
        if kind == "bg":
            if cur_bg is not None and val != cur_bg:
                raw_items.append(("sep", SCENE_SEP))
            cur_bg = str(val)
        elif kind == "img":
            stem = str(val)
            if stem != last_img:
                cap = assets_by_id[stem].get("caption", stem)
                raw_items.append(("img", {"kind": "image", "asset_id": stem, "caption": cap}))
                last_img = stem
        elif kind == "rec":
            raw_items.append(("rec", dict(val)))  # type: ignore[arg-type]

    recs: list[dict] = []
    pending_sep = False
    chars_since_sep = 0
    for typ, obj in raw_items:
        if typ == "sep":
            if recs and recs[-1].get("kind") != "image" and chars_since_sep >= 350:
                pending_sep = True
        elif typ == "img":
            pending_sep = False
            recs.append(obj)  # type: ignore[arg-type]
        else:
            if pending_sep and recs and recs[-1].get("kind") != "image":
                recs.append(dict(SCENE_SEP))
                chars_since_sep = 0
            pending_sep = False
            recs.append(obj)  # type: ignore[arg-type]
            chars_since_sep += len(obj.get("text", ""))  # type: ignore[union-attr]
    return recs, cur_bg


def snippet(recs: list[dict], max_len: int = 20) -> str:
    for r in recs:
        if r.get("kind") in ("narration", "speech"):
            t = r.get("text", "").strip()
            if t:
                return (t[: max_len - 1] + "…") if len(t) > max_len else t
    return "繼續"


def build_appendix_nodes(font: FontTable, nodes: dict[str, dict]) -> list[dict]:
    """Build clean standalone appendix nodes for TIPS, Twipo, Mail, Geotag."""
    routes: list[dict] = []

    # 1. TIPS
    tips_recs = [r for r in parse_msb(MSB_DIR / "_TIPS_00.msb", font) if clean_text(r.get("text", ""))]
    t_out = [{"kind": "narration", "speaker": "", "text": "以下收錄《Robotics;Notes》ＴＩＰＳ用語集詞條。"}]
    for r in tips_recs[4:]:  # skip UI header prompts
        txt = clean_text(r["text"])
        if txt:
            t_out.append({"kind": "narration", "speaker": "", "text": txt})
    nodes["appendix_tips"] = {"title": "附錄一　ＴＩＰＳ用語集", "node_type": "scene", "records": t_out}
    routes.append({
        "id": "appendix_tips",
        "part_title": "附錄一　ＴＩＰＳ用語集",
        "divider_title": "附錄一　ＴＩＰＳ用語集",
        "entry": "appendix_tips",
        "standalone": True,
    })

    # 2. Twipo (exclude trailing テスト debug strings)
    tw_recs = [r for r in parse_msb(MSB_DIR / "_TWIPO_00.msb", font) if clean_text(r.get("text", ""))]
    tw_out = [{"kind": "narration", "speaker": "", "text": "以下收錄遊戲內社群軟體「Ｔｗｉｐｏ」帳號名冊與貼文紀錄。"}]
    for r in tw_recs:
        txt = clean_text(r["text"])
        if txt and txt != "テスト":
            tw_out.append({"kind": "narration", "speaker": "", "text": txt})
    nodes["appendix_twipo"] = {"title": "附錄二　Ｔｗｉｐｏ（使用者名冊與貼文）", "node_type": "scene", "records": tw_out}
    routes.append({
        "id": "appendix_twipo",
        "part_title": "附錄二　Ｔｗｉｐｏ（使用者名冊與貼文）",
        "divider_title": "附錄二　Ｔｗｉｐｏ",
        "entry": "appendix_twipo",
        "standalone": True,
    })

    # 3. Mail
    mail_recs = [r for r in parse_msb(MSB_DIR / "_MAIL_00.msb", font) if clean_text(r.get("text", ""))]
    m_out = [{"kind": "narration", "speaker": "", "text": "以下收錄遊戲內收發郵件紀錄。"}]
    for r in mail_recs:
        txt = clean_text(r["text"])
        if txt:
            m_out.append({"kind": "narration", "speaker": "", "text": txt})
    nodes["appendix_mail"] = {"title": "附錄三　郵件紀錄", "node_type": "scene", "records": m_out}
    routes.append({
        "id": "appendix_mail",
        "part_title": "附錄三　郵件紀錄",
        "divider_title": "附錄三　郵件紀錄",
        "entry": "appendix_mail",
        "standalone": True,
    })

    # 4. Geotag
    geo_recs = [r for r in parse_msb(MSB_DIR / "_GEOTAG_00.msb", font) if clean_text(r.get("text", ""))]
    g_out = [{"kind": "narration", "speaker": "", "text": "以下收錄居爾艾波與地理標籤資料。"}]
    for r in geo_recs:
        txt = clean_text(r["text"])
        if txt:
            g_out.append({"kind": "narration", "speaker": "", "text": txt})
    nodes["appendix_geotag"] = {"title": "附錄四　地標與居爾艾波資料", "node_type": "scene", "records": g_out}
    routes.append({
        "id": "appendix_geotag",
        "part_title": "附錄四　地標與居爾艾波資料",
        "divider_title": "附錄四　地標與資料",
        "entry": "appendix_geotag",
        "standalone": True,
    })

    return routes


def main() -> None:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    assets = manifest["assets"]
    assets_by_id = {a["asset_id"]: a for a in assets if not a.get("is_cover")}

    cpk = Cpk(GAME_DIR / "script.cpk")
    names = [e["name"] for e in cpk.entries]
    scx_map = {e["name"]: cpk.read(e) for e in cpk.entries}
    font = FontTable(FONT.read_bytes())
    bg_by_id = load_bg_id_map()

    # Parse MAIN00.scx labels to recover exact script sequences per route
    mb = scx_map["MAIN00.scx"]
    _, mso, _ = struct.unpack_from("<III", mb, 0)
    mlbl0 = struct.unpack_from("<I", mb, 12)[0]
    mnl = (mlbl0 - 12) // 4
    mlbls = list(struct.unpack_from(f"<{mnl}I", mb, 12))

    def main_scripts_in(lbl_indices: list[int]) -> list[str]:
        res: list[str] = []
        for li in lbl_indices:
            s = mlbls[li]
            e = mlbls[li + 1] if li + 1 < mnl else mso
            ch = mb[s:e]
            p = 0
            while p < len(ch) - 6:
                if ch[p : p + 4] == b"\x00\x04\x83\x00":
                    v = eval_sc3_int(ch, p + 5)
                    if v is not None and v < len(names):
                        nm = Path(names[v]).stem
                        if nm.startswith("RN"):
                            res.append(nm)
                p += 1
        return res

    # Cache parsed MSB per RN script
    msb_cache: dict[str, dict[int, dict]] = {}

    def get_id2rec(stem: str) -> dict[int, dict]:
        if stem not in msb_cache:
            mp = MSB_DIR / f"{stem}_00.msb"
            if mp.exists():
                msb_cache[stem] = {r["id"]: r for r in parse_msb(mp, font)}
            else:
                msb_cache[stem] = {}
        return msb_cache[stem]

    nodes: dict[str, dict] = {}
    edges: list[dict] = []
    last_bg: str | None = None

    def add_rn_script(stem: str, forced_title: str | None = None) -> tuple[str | None, list[tuple[str, dict]]]:
        """Build node(s) for one RN*.scx, handling Deluoode Map Searches & Kill-Ballad QTEs."""
        nonlocal last_bg
        scx_buf = scx_map[f"{stem}.scx"]
        id2rec = get_id2rec(stem)
        per_lbl = extract_label_events(scx_buf, id2rec, bg_by_id, assets_by_id)
        nl = len(per_lbl)

        # Fallback: if a few scripts use MSB order directly and had 0 Mes calls, use MSB
        all_ev = [e for sub in per_lbl for e in sub]
        if not any(e[1] == "rec" for e in all_ev):
            msb_recs = [
                (i, "rec", {"kind": "speech", "speaker": clean_text(r["speaker"]), "text": clean_text(r["text"])} if clean_text(r["speaker"]) else {"kind": "narration", "speaker": "", "text": clean_text(r["text"])})
                for i, r in enumerate(sorted(id2rec.values(), key=lambda x: x["id"]))
                if clean_text(r.get("text", ""))
            ]
            if not msb_recs:
                return None, []
            recs, last_bg = events_to_records(msb_recs, assets_by_id, last_bg)
            nid = stem
            nodes[nid] = {"title": forced_title or f"{stem} · {snippet(recs, 16)}", "node_type": "scene", "records": recs}
            return nid, [(nid, {})]

        # Special case 1: Deluoode Map Searches (5 scripts)
        if stem in DELUOODE_SCRIPTS:
            prompt, wrong_rng, ok_lbl = DELUOODE_SCRIPTS[stem]
            pre_ev = [e for li in range(min(wrong_rng.start, nl)) for e in per_lbl[li]]
            pre_recs, last_bg = events_to_records(pre_ev, assets_by_id, last_bg)
            if not pre_recs:
                pre_recs = [{"kind": "narration", "speaker": "", "text": prompt}]
            pre_nid = f"{stem}_map"
            nodes[pre_nid] = {"title": forced_title or f"{stem} · Deluoode 地圖檢索", "node_type": "scene", "records": pre_recs}

            ok_ev = [e for li in range(ok_lbl, nl) for e in per_lbl[li]]
            ok_recs, last_bg = events_to_records(ok_ev, assets_by_id, last_bg)
            if not ok_recs:
                ok_recs = [{"kind": "narration", "speaker": "", "text": "抵達正確目標地點。"}]
            ok_nid = f"{stem}_ok"
            nodes[ok_nid] = {"title": f"{stem} · {snippet(ok_recs, 16)}", "node_type": "scene", "records": ok_recs}

            oidx = 0
            for wl in wrong_rng:
                if wl >= nl:
                    continue
                wrecs, _ = events_to_records(per_lbl[wl], assets_by_id, last_bg)
                if not wrecs:
                    continue
                wnid = f"{stem}_w{wl}"
                clabel = f"地圖前往：{snippet(wrecs, 16)}"
                nodes[wnid] = {"title": f"{stem} · {snippet(wrecs, 14)}", "node_type": "scene", "records": wrecs}
                edges.append({
                    "src_node": pre_nid,
                    "dst_node": wnid,
                    "order_idx": oidx,
                    "edge_type": "choice",
                    "choice_text": clabel,
                    "condition": "",
                    "effects": {},
                    "is_dead_end": 0,
                })
                edges.append({
                    "src_node": wnid,
                    "dst_node": ok_nid,
                    "order_idx": 0,
                    "edge_type": "flow",
                    "choice_text": "",
                    "condition": "",
                    "effects": {},
                    "is_dead_end": 0,
                })
                oidx += 1

            edges.append({
                "src_node": pre_nid,
                "dst_node": ok_nid,
                "order_idx": oidx,
                "edge_type": "choice",
                "choice_text": f"正確地點：{snippet(ok_recs, 16)}",
                "condition": "",
                "effects": {},
                "is_dead_end": 0,
            })
            return pre_nid, [(ok_nid, {})]

        # Special case 2: Kill-Ballad QTEs in RN12_15B, RN12_15C, RN12_15E
        if stem == "RN12_15B":
            pre_recs, last_bg = events_to_records(per_lbl[1] + per_lbl[2], assets_by_id, last_bg)
            ok_recs, last_bg = events_to_records(per_lbl[4], assets_by_id, last_bg)
            bad_recs, last_bg = events_to_records(per_lbl[6], assets_by_id, last_bg)
            n_pre, n_ok, n_bad = f"{stem}_pre", f"{stem}_ok", f"{stem}_bad"
            nodes[n_pre] = {"title": forced_title or f"{stem} · 殺戮詩曲對決（４影格輸入）", "node_type": "scene", "records": pre_recs}
            nodes[n_ok] = {"title": f"{stem} · 破甲槍發射！", "node_type": "scene", "records": ok_recs}
            nodes[n_bad] = {"title": f"{stem} · 輸入失敗", "node_type": "scene", "records": bad_recs}
            edges.append({"src_node": n_pre, "dst_node": n_ok, "order_idx": 0, "edge_type": "choice", "choice_text": "精準輸入指令：破甲槍發射！", "condition": "", "effects": {}, "is_dead_end": 0})
            edges.append({"src_node": n_pre, "dst_node": n_bad, "order_idx": 1, "edge_type": "choice", "choice_text": "錯過時機（輸入失敗）", "condition": "", "effects": {"決戰失誤": 1}, "is_dead_end": 0})
            return n_pre, [(n_ok, {"bad": False}), (n_bad, {"bad": True})]

        if stem == "RN12_15C":
            n_pre = f"{stem}_pre"
            pre_recs, last_bg = events_to_records(per_lbl[1], assets_by_id, last_bg)
            nodes[n_pre] = {"title": forced_title or f"{stem} · 連續發動對決", "node_type": "scene", "records": pre_recs}
            ok1_recs, last_bg = events_to_records(per_lbl[4], assets_by_id, last_bg)
            bad1_recs, last_bg = events_to_records(per_lbl[6], assets_by_id, last_bg)
            ok2_recs, last_bg = events_to_records(per_lbl[8], assets_by_id, last_bg)
            bad2_recs, last_bg = events_to_records(per_lbl[10], assets_by_id, last_bg)
            tail_recs, last_bg = events_to_records([e for li in (12, 13, 14, 15) for e in per_lbl[li]], assets_by_id, last_bg)

            n_ok1, n_bad1, n_ok2, n_bad2, n_tail = f"{stem}_ok1", f"{stem}_bad1", f"{stem}_ok2", f"{stem}_bad2", f"{stem}_tail"
            nodes[n_ok1] = {"title": f"{stem} · 第一階段成功", "node_type": "scene", "records": ok1_recs}
            nodes[n_bad1] = {"title": f"{stem} · 第一階段失誤", "node_type": "scene", "records": bad1_recs}
            nodes[n_ok2] = {"title": f"{stem} · 第二階段成功", "node_type": "scene", "records": ok2_recs}
            nodes[n_bad2] = {"title": f"{stem} · 第二階段失誤", "node_type": "scene", "records": bad2_recs}
            nodes[n_tail] = {"title": f"{stem} · 第三階段輸入", "node_type": "scene", "records": tail_recs}

            edges.append({"src_node": n_pre, "dst_node": n_ok1, "order_idx": 0, "edge_type": "choice", "choice_text": "把握時機：就是現在！", "condition": "", "effects": {}, "is_dead_end": 0})
            edges.append({"src_node": n_pre, "dst_node": n_bad1, "order_idx": 1, "edge_type": "choice", "choice_text": "指令失誤（劇痛中斷）", "condition": "", "effects": {"決戰失誤": 1}, "is_dead_end": 0})
            edges.append({"src_node": n_ok1, "dst_node": n_ok2, "order_idx": 0, "edge_type": "choice", "choice_text": "連續輸入：去吧——！", "condition": "", "effects": {}, "is_dead_end": 0})
            edges.append({"src_node": n_ok1, "dst_node": n_bad2, "order_idx": 1, "edge_type": "choice", "choice_text": "連續指令失誤", "condition": "", "effects": {"決戰失誤": 1}, "is_dead_end": 0})
            edges.append({"src_node": n_ok2, "dst_node": n_tail, "order_idx": 0, "edge_type": "flow", "choice_text": "", "condition": "", "effects": {}, "is_dead_end": 0})
            return n_pre, [(n_tail, {"bad": False}), (n_bad1, {"bad": True}), (n_bad2, {"bad": True})]

        if stem == "RN12_15E":
            pre_recs, last_bg = events_to_records(per_lbl[1], assets_by_id, last_bg)
            ok_recs, last_bg = events_to_records(per_lbl[4], assets_by_id, last_bg)
            bad_recs, last_bg = events_to_records(per_lbl[6], assets_by_id, last_bg)
            tail_recs, last_bg = events_to_records([e for li in range(8, nl) for e in per_lbl[li]], assets_by_id, last_bg)
            n_pre, n_ok, n_bad, n_tail = f"{stem}_pre", f"{stem}_ok", f"{stem}_bad", f"{stem}_tail"
            nodes[n_pre] = {"title": forced_title or f"{stem} · 最終決戰指令", "node_type": "scene", "records": pre_recs}
            nodes[n_ok] = {"title": f"{stem} · 致命一擊成功", "node_type": "scene", "records": ok_recs}
            nodes[n_bad] = {"title": f"{stem} · 最終決戰失誤", "node_type": "scene", "records": bad_recs}
            nodes[n_tail] = {"title": f"{stem} · 最終必殺一擊", "node_type": "scene", "records": tail_recs}
            edges.append({"src_node": n_pre, "dst_node": n_ok, "order_idx": 0, "edge_type": "choice", "choice_text": "發動超級鋼製１號必殺一擊", "condition": "", "effects": {}, "is_dead_end": 0})
            edges.append({"src_node": n_pre, "dst_node": n_bad, "order_idx": 1, "edge_type": "choice", "choice_text": "指令失敗（未能擊中）", "condition": "", "effects": {"決戰失誤": 1}, "is_dead_end": 0})
            edges.append({"src_node": n_ok, "dst_node": n_tail, "order_idx": 0, "edge_type": "flow", "choice_text": "", "condition": "", "effects": {}, "is_dead_end": 0})
            return n_pre, [(n_tail, {"bad": False}), (n_bad, {"bad": True})]

        # Standard linear RN script
        recs, last_bg = events_to_records(all_ev, assets_by_id, last_bg)
        if not recs:
            return None, []
        nid = stem
        nodes[nid] = {
            "title": forced_title or f"{stem} · {snippet(recs, 16)}",
            "node_type": "scene",
            "records": recs,
        }
        return nid, [(nid, {})]

    def build_chain(stems: list[str]) -> tuple[str | None, list[tuple[str, dict]]]:
        chain_ent = None
        prev_exs: list[tuple[str, dict]] = []
        for stem in stems:
            ent, exs = add_rn_script(stem, forced_title=PHASE_HEADERS.get(stem))
            if not ent:
                continue
            if chain_ent is None:
                chain_ent = ent
            for idx, (src, meta) in enumerate(prev_exs):
                edges.append({
                    "src_node": src,
                    "dst_node": ent,
                    "order_idx": idx,
                    "edge_type": "flow",
                    "choice_text": "",
                    "condition": "",
                    "effects": {},
                    "is_dead_end": 0,
                })
            prev_exs = exs
        return chain_ent, prev_exs

    # Build Phase 1..5 common + Twipo branch point at RN05_20A
    common_stems = main_scripts_in([2, 3, 4, 5, 6, 7, 8])
    c_ent, c_exs = build_chain(common_stems)

    # Phase 5 (綯線: L09), Phase 6 (淳和線: L11), Phase 7 (芙勞線: L13), Phase 8 (愛理線: L15)
    p5_ent, p5_exs = build_chain(main_scripts_in([9]))
    p6_ent, p6_exs = build_chain(main_scripts_in([11]))
    p7_ent, p7_exs = build_chain(main_scripts_in([13]))
    p8_ent, p8_exs = build_chain(main_scripts_in([15]))

    # Phase 9 (L16), Phase 10..12 pre-battle (L17..20)
    p9_ent, p9_exs = build_chain(main_scripts_in([16]))
    p10_12a_ent, p10_12a_exs = build_chain(main_scripts_in([17, 18, 19, 20]))

    # Phase 12 Kill-Ballad Battle (L21): RN12_15A..E + I..L + RN12_16A
    battle_stems = main_scripts_in([21])
    nodes["end_rn_bad"] = {
        "title": "【殺戮詩曲決戰 ＢＡＤ ＥＮＤ】",
        "node_type": "end_bad",
        "records": [{"kind": "narration", "speaker": "", "text": "在決戰指令輸入中失誤，超級鋼製１號遭到擊毀，達成【BAD END】。"}],
    }
    prev_battle = p10_12a_exs
    for stem in battle_stems:
        ent, exs = add_rn_script(stem)
        if not ent:
            continue
        for idx, (src, meta) in enumerate(prev_battle):
            if meta.get("bad"):
                edges.append({"src_node": src, "dst_node": "end_rn_bad", "order_idx": idx, "edge_type": "cond", "choice_text": "", "condition": "若決戰失誤 ≥ 1", "effects": {}, "is_dead_end": 1})
            else:
                edges.append({"src_node": src, "dst_node": ent, "order_idx": idx, "edge_type": "flow", "choice_text": "", "condition": "", "effects": {}, "is_dead_end": 0})
        prev_battle = exs
    p12_end_exs = prev_battle

    # Terminal End Nodes
    nodes["end_phase05"] = {"title": "【ＰＨＡＳＥ０５ 綯線 ＥＮＤ】", "node_type": "end_good", "records": [{"kind": "narration", "speaker": "", "text": "PHASE 05（天王寺綯線）通關。"}]}
    nodes["end_phase06"] = {"title": "【ＰＨＡＳＥ０６ 淳和線 ＥＮＤ】", "node_type": "end_good", "records": [{"kind": "narration", "speaker": "", "text": "PHASE 06（大德淳和線）通關。"}]}
    nodes["end_phase07"] = {"title": "【ＰＨＡＳＥ０７ 芙勞線 ＥＮＤ】", "node_type": "end_good", "records": [{"kind": "narration", "speaker": "", "text": "PHASE 07（神代芙勞線）通關。"}]}
    nodes["end_phase08"] = {"title": "【ＰＨＡＳＥ０８ 愛理線 ＥＮＤ】", "node_type": "end_good", "records": [{"kind": "narration", "speaker": "", "text": "PHASE 08（行舟愛理線）通關。"}]}
    nodes["end_phase09"] = {"title": "【ＰＨＡＳＥ０９ ＥＮＤ】", "node_type": "end_good", "records": [{"kind": "narration", "speaker": "", "text": "PHASE 09 通關，尚未解鎖最終篇。"}]}
    nodes["end_rn_true"] = {"title": "【ＰＨＡＳＥ１２ ＴＲＵＥ ＥＮＤ】", "node_type": "end_true", "records": [{"kind": "narration", "speaker": "", "text": "擊敗澤田與君島報告陰謀，迎來最終真結局【TRUE END】。"}]}

    # Link route forks and endings
    for src, _ in c_exs:
        edges.append({"src_node": src, "dst_node": p6_ent, "order_idx": 0, "edge_type": "cond", "choice_text": "", "condition": "若進入淳和線 ≥ 1", "effects": {}, "is_dead_end": 0})
        edges.append({"src_node": src, "dst_node": p7_ent, "order_idx": 1, "edge_type": "cond", "choice_text": "", "condition": "若進入芙勞線 ≥ 1", "effects": {}, "is_dead_end": 0})
        edges.append({"src_node": src, "dst_node": p8_ent, "order_idx": 2, "edge_type": "cond", "choice_text": "", "condition": "若進入愛理線 ≥ 1", "effects": {}, "is_dead_end": 0})
        edges.append({"src_node": src, "dst_node": p5_ent, "order_idx": 3, "edge_type": "cond", "choice_text": "", "condition": "否則", "effects": {}, "is_dead_end": 0})

    for src, _ in p5_exs:
        edges.append({"src_node": src, "dst_node": "end_phase05", "order_idx": 0, "edge_type": "flow", "choice_text": "", "condition": "", "effects": {}, "is_dead_end": 0})
    for src, _ in p6_exs:
        edges.append({"src_node": src, "dst_node": "end_phase06", "order_idx": 0, "edge_type": "flow", "choice_text": "", "condition": "", "effects": {}, "is_dead_end": 0})
    for src, _ in p7_exs:
        edges.append({"src_node": src, "dst_node": "end_phase07", "order_idx": 0, "edge_type": "flow", "choice_text": "", "condition": "", "effects": {}, "is_dead_end": 0})
    for src, _ in p8_exs:
        edges.append({"src_node": src, "dst_node": p9_ent, "order_idx": 0, "edge_type": "cond", "choice_text": "", "condition": "若解鎖真相篇 ≥ 1", "effects": {}, "is_dead_end": 0})
        edges.append({"src_node": src, "dst_node": "end_phase08", "order_idx": 1, "edge_type": "cond", "choice_text": "", "condition": "否則", "effects": {}, "is_dead_end": 0})
    for src, _ in p9_exs:
        edges.append({"src_node": src, "dst_node": p10_12a_ent, "order_idx": 0, "edge_type": "cond", "choice_text": "", "condition": "若解鎖最終決戰 ≥ 1", "effects": {}, "is_dead_end": 0})
        edges.append({"src_node": src, "dst_node": "end_phase09", "order_idx": 1, "edge_type": "cond", "choice_text": "", "condition": "否則", "effects": {}, "is_dead_end": 0})
    for src, meta in p12_end_exs:
        if meta.get("bad"):
            edges.append({"src_node": src, "dst_node": "end_rn_bad", "order_idx": 0, "edge_type": "cond", "choice_text": "", "condition": "若決戰失誤 ≥ 1", "effects": {}, "is_dead_end": 1})
        else:
            edges.append({"src_node": src, "dst_node": "end_rn_true", "order_idx": 0, "edge_type": "flow", "choice_text": "", "condition": "", "effects": {}, "is_dead_end": 0})

    appendix_routes = build_appendix_nodes(font, nodes)

    config = {
        "long_fork_chars": 100000,
        "walkthrough_routes": [
            {
                "id": "phase05_nae",
                "part_title": "共通篇與支線一　ＰＨＡＳＥ01～05（綯線）",
                "divider_title": "ＰＨＡＳＥ01～05（綯線）",
                "entry": c_ent,
                "target_ends": ["end_phase05"],
                "avoid_nodes": [p6_ent, p7_ent, p8_ent],
                "clear_effects": {"進入淳和線": 0, "進入芙勞線": 0, "進入愛理線": 0},
            },
            {
                "id": "phase06_junna",
                "part_title": "支線二　ＰＨＡＳＥ06（淳和線）",
                "divider_title": "ＰＨＡＳＥ06（淳和線）",
                "entry": p6_ent,
                "target_ends": ["end_phase06"],
                "avoid_nodes": [],
                "clear_effects": {},
            },
            {
                "id": "phase07_frau",
                "part_title": "支線三　ＰＨＡＳＥ07（芙勞線）",
                "divider_title": "ＰＨＡＳＥ07（芙勞線）",
                "entry": p7_ent,
                "target_ends": ["end_phase07"],
                "avoid_nodes": [],
                "clear_effects": {},
            },
            {
                "id": "phase08_airi",
                "part_title": "支線四　ＰＨＡＳＥ08（愛理線）",
                "divider_title": "ＰＨＡＳＥ08（愛理線）",
                "entry": p8_ent,
                "target_ends": ["end_phase08"],
                "avoid_nodes": [p9_ent],
                "clear_effects": {"解鎖真相篇": 0},
            },
            {
                "id": "phase09_12_true",
                "part_title": "終章　ＰＨＡＳＥ09～12（真結局）",
                "divider_title": "ＰＨＡＳＥ09～12（真結局）",
                "entry": p9_ent,
                "target_ends": ["end_rn_true"],
                "avoid_nodes": ["end_phase09", "end_rn_bad"],
                "clear_effects": {"解鎖最終決戰": 1, "決戰失誤": 0},
            },
            *appendix_routes,
        ],
    }

    db = StoryGraphDB(DEFAULT_DB_PATH)
    db.replace_book(
        book_id=BOOK_ID,
        title=BOOK_ID,
        engine="MAGES/5pb SC3 (CPK + MSB + bg.cpk inline Event CGs)",
        entry_node=c_ent,
        config=config,
        nodes=nodes,
        edges=edges,
        assets=assets,
    )
    print(f"Imported {BOOK_ID}: {len(nodes)} nodes, {len(edges)} edges, {len(assets)} assets")


if __name__ == "__main__":
    main()
