#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract & build 039-Sekien no Inganock and 041-Shikkoku no Sharnoth (FVR CN).

Reads the decrypted MoleBox `*_FVR_cn.xfl` archives via `engine_liarsoft.read_molebox`,
parses indexed FVR `.gsc` scripts with `gsc_fvr_records` + transcribed Chinese
`gfNNN.wcg` speaker plates, extracts `041` WCG Event CGs + VNDB `v1027` cover,
and emits the flat and tree JSONs for `migrate_books.py`.
"""
from __future__ import annotations

import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

import requests

TOOLS = Path(__file__).resolve().parent
REPO = TOOLS.parent
DATA = REPO / "data"
RECORDS = DATA / "nitro_records"
CG_ROOT = DATA / "cg_assets"

sys.path.insert(0, str(TOOLS))

import emit  # noqa: E402
import engine_liarsoft as E  # noqa: E402
import engine_liarsoft_names as N  # noqa: E402
import extract_cg_tier2 as cg2  # noqa: E402
import vndb  # noqa: E402

INGA_DIR = Path(
    r"F:\Galgame\_extract_zh\039-Sekien no Inganock"
    r"\赫炎的印加诺克 ～What a beautiful people～Full voice ReBORN"
    r"\赫炎的印加诺克 ～What a beautiful people～Full voice ReBORN"
)
SHAR_DIR = Path(
    r"F:\Galgame\_extract_zh\041-Shikkoku no Sharnoth"
    r"\漆黑的夏尔诺斯～何等美好的明日～全语音重生版"
)

CN = "零一二三四五六七八九十"


def cn_num(n: int) -> str:
    if n <= 10:
        return "十" if n == 10 else CN[n]
    if n < 20:
        return "十" + CN[n - 10]
    t, o = divmod(n, 10)
    return CN[t] + "十" + (CN[o] if o else "")


# Transcribed from inganock_FVR_cn.xfl grpo/0001..0012.wcg
INGA_CHAPTERS = [
    (1, "天空，暖阳成双", 11, 31, "寂／琪雅／撒冷／艾缇"),
    (2, "而今，一篇童话", 12, 32, "寂／琪雅／尼亚诺／艾缇"),
    (3, "曲调，若能奏响", 13, 33, "寂／琪雅／多萝茜／凯尔"),
    (4, "镜中，纵使无物", 14, 34, "寂／琪雅／艾缇／自动人偶"),
    (5, "当下，泪已成灰", 15, 35, "寂／琪雅／黑衣之子／阿格尼丝＆弗朗西斯卡"),
    (6, "窗外，在雨夜中", 16, 36, "寂／玛格达鲁／少年／凯尔"),
    (7, "声音，纵是无途", 17, 37, "寂／科鲁西／萨拉／凯尔"),
    (8, "死亡，幕间其声", 18, 38, "寂／凯尔／露尔哈"),
    (9, "花朵，辉光一物", 19, 39, "寂／琪雅／尼亚诺／珞姆·雷姆珞／艾缇"),
    (10, "花朵，待其傲放", 20, 40, "寂／佩特罗娜／凯尔／珞姆·雷姆珞"),
    (11, "我心，何处可循", 21, 41, "寂／珞姆·雷姆珞／艾缇／凯尔"),
    (12, "赫炎的印加诺克", 22, 42, "寂／珞姆·雷姆珞／露尔哈／凯尔"),
]


def _extract_scripts(xfl_path: Path, spec_key: str, slot_map: dict[str, str]) -> dict[int, list[dict]]:
    vfs = E.read_molebox(xfl_path, spec_key, prefixes=("scr\\",))
    by_num: dict[int, list[dict]] = {}
    for nm, blob in sorted(vfs.items()):
        stem = Path(nm.replace("\\", "/")).stem
        if not stem.isdigit():
            continue
        recs = E.gsc_fvr_records(blob, codec="gbk", slot_map=slot_map)
        if recs:
            by_num[int(stem)] = recs
    return by_num


def build_inganock_cn() -> None:
    xfl = INGA_DIR / "inganock_FVR_cn.xfl"
    by_num = _extract_scripts(xfl, "039", N.SLOTS_039_CN)
    raw_by_num = _extract_scripts(xfl, "039", {})

    def make_flat(src: dict[int, list[dict]]) -> list[dict]:
        recs: list[dict] = []
        for n in sorted(src):
            recs.append({"kind": "part", "speaker": "", "text": f"第 {n:04d} 号脚本"})
            recs.extend(src[n])
        return recs

    flat_raw = make_flat(raw_by_num)
    flat_named = make_flat(by_num)

    common_meta = dict(
        file="inganock_FVR_cn.xfl (MoleBox 2.6 / IDEA, 399 .gsc) + grpo.xfl (12 章卡)",
        codec="gbk",
        engine="liarsoft",
        tag="熟肉",
        cover="data/cg_assets/039-Sekien no Inganock/cover.jpg",
    )
    emit.write_book(
        root="039-Sekien no Inganock",
        records=flat_raw,
        title="赫炎的印加诺克",
        note="取自 FVR 中文补丁包 inganock_FVR_cn.xfl（MoleBox 2.6 IDEA 解密 + zlib 解压），GBK 编码。",
        **common_meta,
    )
    emit.write_book(
        root="039-Sekien no Inganock-named",
        records=flat_named,
        title="赫炎的印加诺克（说话人已还原真名）",
        note="取自 inganock_FVR_cn.xfl 内置的说话人槽位与 grps/gfNNN.wcg 中文名片还原真名。",
        **common_meta,
    )

    # Build 12-chapter tree preserving exact conservation against flat_named
    tree_recs: list[dict] = []
    used: set[int] = set()

    def head_line(block: int) -> str:
        for n in sorted(by_num):
            if n // 100 == block and by_num[n]:
                r = by_num[n][0]
                return (r["speaker"] + "：" if r["speaker"] else "") + r["text"]
        return "（本块无正文）"

    for no, ctitle, pro, main, cast in INGA_CHAPTERS:
        pro_nums = sorted(n for n in by_num if n // 100 == pro)
        main_nums = sorted(n for n in by_num if n // 100 == main)
        nums = pro_nums + main_nums
        if not nums:
            continue
        n_rec = sum(len(by_num[n]) for n in nums)
        n_char = sum(len(r["text"]) for n in nums for r in by_num[n])
        label = "最终章" if no == 12 else f"第{cn_num(no)}章"
        tree_recs.append({"kind": "part", "speaker": "", "text": f"第{cn_num(no)}部　{label}『{ctitle}』　{len(nums)} 幕 / {n_rec} 段 / {n_char} 字"})
        tree_recs.append({"kind": "section", "speaker": "", "text": f"▸ 本章主要视角：{cast}　前段 {'/'.join(f'{n:04d}' for n in pro_nums)}，本篇 {'/'.join(f'{n:04d}' for n in main_nums)}。"})
        if pro_nums:
            p_rec = sum(len(by_num[n]) for n in pro_nums)
            p_char = sum(len(r["text"]) for n in pro_nums for r in by_num[n])
            tree_recs.append({"kind": "section", "speaker": "", "text": f"▸ 前段（{pro}xx）：{len(pro_nums)} 幕 / {p_rec} 段 / {p_char} 字　首行：「{head_line(pro)}」"})
            for n in pro_nums:
                tree_recs.append({"kind": "section", "speaker": "", "text": f"第 {n:04d} 号脚本"})
                tree_recs.extend(by_num[n])
            used |= set(pro_nums)
        if main_nums:
            m_rec = sum(len(by_num[n]) for n in main_nums)
            m_char = sum(len(r["text"]) for n in main_nums for r in by_num[n])
            tree_recs.append({"kind": "section", "speaker": "", "text": f"▸ 心之声（{main}xx）：{len(main_nums)} 幕 / {m_rec} 段 / {m_char} 字"})
            for n in main_nums:
                tree_recs.append({"kind": "section", "speaker": "", "text": f"第 {n:04d} 号脚本"})
                tree_recs.extend(by_num[n])
            used |= set(main_nums)

    rest = sorted(n for n in by_num if n not in used)
    if rest:
        tree_recs.append({"kind": "part", "speaker": "", "text": "附录　系统脚本与玩法说明"})
        for n in rest:
            tree_recs.append({"kind": "section", "speaker": "", "text": f"第 {n:04d} 号脚本"})
            tree_recs.extend(by_num[n])

    # Strict multiset conservation check
    want = Counter(r["text"] for r in flat_named if r["kind"] in emit.TEXT_KINDS)
    got = Counter(r["text"] for r in tree_recs if r["kind"] in emit.TEXT_KINDS)
    assert want == got, f"039 tree conservation mismatch: {len(want)} vs {len(got)}"

    out = emit.write_book(
        root="039-Sekien no Inganock-named-tree",
        records=tree_recs,
        title="赫炎的印加诺克（十二章全中文合订本）",
        note="从 inganock_FVR_cn.xfl 静态提取全部中文脚本并按 12 章前段/心之声结构重排，说话人已按 grps/gfNNN.wcg 中文名片还原。",
        **common_meta,
    )
    print("[039] wrote", out, "scripts=", len(by_num))


SHAR_CHAPTERS = [
    (1, "第一章　伦敦与暗夜的低语", 1000, 1050, 1099),
    (2, "第二章　红茶馆与白昼的阴影", 1100, 1150, 1199),
    (3, "第三章　舞台与梦境的缝隙", 1200, 1250, 1299),
    (4, "第四章　塔影与往昔的电报", 1300, 1350, 1399),
    (5, "第五章　终末的钟声与漆黑之夏尔诺斯", 1400, 1450, 1499),
]


def _extract_sharnoth_cgs_and_cover() -> str:
    book_id = "041-Shikkoku no Sharnoth"
    out_dir = CG_ROOT / book_id
    out_dir.mkdir(parents=True, exist_ok=True)
    cover_path = out_dir / "cover.jpg"
    if not cover_path.is_file() or cover_path.stat().st_size == 0:
        vn = vndb.vn_by_id("v1027")
        img_url = ((vn or {}).get("image") or {}).get("url") or "https://t.vndb.org/cv/48/94848.jpg"
        proxies = [None, {"http": os.environ.get("VN_PROXY", "http://127.0.0.1:7897"), "https": os.environ.get("VN_PROXY", "http://127.0.0.1:7897")}]
        for px in proxies:
            try:
                r = requests.get(img_url, timeout=45, proxies=px)
                if r.status_code == 200 and len(r.content) > 1000:
                    cg2._save_image_as_rgb_jpeg(r.content, cover_path, min_w=100, min_h=100, check_alpha=False)
                    break
            except requests.RequestException:
                continue

    grpe = SHAR_DIR / "grpe.xfl"
    candidates = []
    for nm in sorted(N.xfl_index(grpe)):
        if not nm.lower().endswith(".wcg"):
            continue
        candidates.append((nm, (lambda _x=grpe, _n=nm: cg2._decode_wcg_to_pil(N.read_xfl_entry(_x, _n)))))

    selected = cg2._select_capped_candidates(candidates, max_cgs=cg2.MAX_CGS_PER_BOOK)
    assets: list[dict] = []
    if cover_path.is_file() and cover_path.stat().st_size > 0:
        from PIL import Image
        with Image.open(cover_path) as im:
            cw, ch = im.size
        assets.append({
            "asset_id": "cover",
            "group_id": "cover",
            "variant_idx": 0,
            "rel_path": cover_path.relative_to(REPO).as_posix(),
            "mime": "image/jpeg",
            "width": cw,
            "height": ch,
            "caption": f"{book_id} 封面 (VNDB v1027)",
            "is_cover": 1,
        })

    for raw_name, gid, v_idx, loader in selected:
        fname = cg2._safe_filename(raw_name, f"cg_{len(assets):03d}")
        dst = out_dir / fname
        if not dst.is_file():
            im = loader()
            if im is None:
                continue
            dims = cg2._save_image_as_rgb_jpeg(im, dst)
        else:
            from PIL import Image
            with Image.open(dst) as im:
                dims = im.size
        if not dims:
            continue
        assets.append({
            "asset_id": Path(fname).stem,
            "group_id": gid,
            "variant_idx": v_idx,
            "rel_path": dst.relative_to(REPO).as_posix(),
            "mime": "image/jpeg",
            "width": dims[0],
            "height": dims[1],
            "caption": Path(raw_name).stem,
            "is_cover": 0,
        })

    (out_dir / "manifest.json").write_text(
        json.dumps({"book_id": book_id, "assets": assets}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"[041] assets={len(assets)} (cover={'yes' if cover_path.is_file() else 'no'}) -> {out_dir}")
    return cover_path.relative_to(REPO).as_posix() if cover_path.is_file() else ""


def build_sharnoth_cn() -> None:
    xfl = SHAR_DIR / "sharnoth_FVR_cn.xfl"
    by_num = _extract_scripts(xfl, "041", N.SLOTS_041_CN)
    cover_rel = _extract_sharnoth_cgs_and_cover()

    flat_recs: list[dict] = []
    for n in sorted(by_num):
        flat_recs.append({"kind": "part", "speaker": "", "text": f"第 {n:04d} 号脚本"})
        flat_recs.extend(by_num[n])

    common_meta = dict(
        file="sharnoth_FVR_cn.xfl (MoleBox Pro / S-box, 159 .gsc) + grpe.xfl (WCG)",
        codec="gbk",
        engine="liarsoft",
        tag="熟肉",
        cover=cover_rel or None,
    )
    emit.write_book(
        root="041-Shikkoku no Sharnoth",
        records=flat_recs,
        title="漆黑的夏尔诺斯",
        note="取自 FVR 中文补丁包 sharnoth_FVR_cn.xfl（MoleBox Pro 8轮 S-box 解密 + zlib 解压），GBK 编码；说话人已按 grps/gfNNN.wcg 中文名片还原。",
        **common_meta,
    )

    tree_recs: list[dict] = []
    used: set[int] = set()
    for no, ctitle, lo, mid, hi in SHAR_CHAPTERS:
        a_nums = sorted(n for n in by_num if lo < n < mid)
        b_nums = sorted(n for n in by_num if mid <= n <= hi)
        nums = a_nums + b_nums
        if not nums:
            continue
        n_rec = sum(len(by_num[n]) for n in nums)
        n_char = sum(len(r["text"]) for n in nums for r in by_num[n])
        tree_recs.append({"kind": "part", "speaker": "", "text": f"{ctitle}　{len(nums)} 幕 / {n_rec} 段 / {n_char} 字"})
        if a_nums:
            tree_recs.append({"kind": "section", "speaker": "", "text": f"▸ {no}-A 前篇（{a_nums[0]:04d}–{a_nums[-1]:04d}）"})
            for n in a_nums:
                tree_recs.append({"kind": "section", "speaker": "", "text": f"第 {n:04d} 号脚本"})
                tree_recs.extend(by_num[n])
            used |= set(a_nums)
        if b_nums:
            tree_recs.append({"kind": "section", "speaker": "", "text": f"▸ {no}-B 后篇（{b_nums[0]:04d}–{b_nums[-1]:04d}）"})
            for n in b_nums:
                tree_recs.append({"kind": "section", "speaker": "", "text": f"第 {n:04d} 号脚本"})
                tree_recs.extend(by_num[n])
            used |= set(b_nums)

    be_nums = sorted(n for n in by_num if 1900 <= n < 2000 and n not in used)
    if be_nums:
        tree_recs.append({"kind": "part", "speaker": "", "text": f"第六部　黑之街探索失败分支（{len(be_nums)} 幕）"})
        for n in be_nums:
            tree_recs.append({"kind": "section", "speaker": "", "text": f"第 {n:04d} 号脚本"})
            tree_recs.extend(by_num[n])
        used |= set(be_nums)

    rest = sorted(n for n in by_num if n not in used)
    if rest:
        tree_recs.append({"kind": "part", "speaker": "", "text": "附录　系统设定・关卡选择・小游戏指南"})
        for n in rest:
            tree_recs.append({"kind": "section", "speaker": "", "text": f"第 {n:04d} 号脚本"})
            tree_recs.extend(by_num[n])

    want = Counter(r["text"] for r in flat_recs if r["kind"] in emit.TEXT_KINDS)
    got = Counter(r["text"] for r in tree_recs if r["kind"] in emit.TEXT_KINDS)
    assert want == got, f"041 tree conservation mismatch: {len(want)} vs {len(got)}"

    out = emit.write_book(
        root="041-Shikkoku no Sharnoth-tree",
        records=tree_recs,
        title="漆黑的夏尔诺斯（全中文重排本）",
        note="从 sharnoth_FVR_cn.xfl 静态提取全部 159 个中文脚本，按 1000.gsc 主线流程分 5 章（每章 A/B 两篇）+ 黑之街失败分支 + 系统指南。",
        **common_meta,
    )
    print("[041] wrote", out, "scripts=", len(by_num))


if __name__ == "__main__":
    build_inganock_cn()
    build_sharnoth_cn()
