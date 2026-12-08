#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Unit and integration tests for branch_judger, story_graph cache, and graph_compile upgrades."""
from __future__ import annotations

import base64
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import sys

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import branch_judger  # noqa: E402
import emit  # noqa: E402
import graph_compile  # noqa: E402
import make_epub  # noqa: E402
import validate_epub  # noqa: E402
from story_graph import StoryGraphDB  # noqa: E402

# 1x1 transparent PNG
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _rec(txt: str, speaker: str = "", kind: str = "text") -> dict:
    r = {"kind": kind, "text": txt}
    if speaker:
        r["speaker"] = speaker
    return r


class GraphCompileDedupTests(unittest.TestCase):
    def test_branch_judgments_cache_and_llm_mock(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "test.sqlite"
            db = StoryGraphDB(db_path)

            shared_a = [_rec(f"第{i}句：大家一起走进古老的校舍走廊。") for i in range(12)]
            shared_b = [_rec(f"第{i}句：大伙儿一同走进了古老的校舍走廊。") for i in range(12)]
            diff_c = [_rec(f"完全无关的第{i}段战斗剧情，剑光闪耀在夜空。") for i in range(12)]

            db.replace_book(
                book_id="syn-cache",
                title="测试缓存作品",
                entry_node="n0",
                nodes={
                    "n0": {"title": "开端", "records": [_rec("开场。")]},
                    "n1": {"title": "分支一", "records": shared_a},
                    "n2": {"title": "分支二", "records": shared_b},
                    "n3": {"title": "分支三", "records": diff_c},
                },
                edges=[
                    {"src_node": "n0", "dst_node": "n1", "choice_text": "选一"},
                    {"src_node": "n0", "dst_node": "n2", "choice_text": "选二"},
                    {"src_node": "n0", "dst_node": "n3", "choice_text": "选三"},
                ],
            )

            # Normalization check: (n2, n1) should store as (n1, n2)
            db.upsert_branch_judgments(
                "syn-cache",
                [{
                    "node_a": "n2",
                    "node_b": "n1",
                    "line_sim": 0.5,
                    "char_sim": 0.85,
                    "same_source": True,
                    "merge_mode": "merge_diff",
                    "model": "auto/ds",
                    "reason": "同幕重译",
                }],
            )
            loaded = db.load_branch_judgments("syn-cache")
            self.assertIn(("n1", "n2"), loaded)
            self.assertEqual(loaded[("n1", "n2")]["merge_mode"], "merge_diff")

            book = db.load_book("syn-cache")
            # Second call with mocked LLM should hit cache with 0 LLM calls
            with mock.patch.object(branch_judger, "judge_pair_with_llm") as m_llm:
                res = branch_judger.judge_book(book, db_path=db_path, use_llm=True)
                m_llm.assert_not_called()
            self.assertEqual(res[("n1", "n2")]["model"], "auto/ds")

            # Refresh with mocked LLM verifies persistence
            with mock.patch.object(
                branch_judger,
                "discover_magpie_config",
                return_value={"base_url": "http://127.0.0.1:3425", "api_key": "k", "model": "auto/ds"},
            ), mock.patch.object(
                branch_judger,
                "judge_pair_with_llm",
                return_value={
                    "node_a": "n1",
                    "node_b": "n2",
                    "line_sim": 0.4,
                    "char_sim": 0.85,
                    "same_source": True,
                    "merge_mode": "merge_diff",
                    "model": "group/auto-ds",
                    "reason": "同幕不同译者",
                },
            ) as m_llm:
                res2 = branch_judger.judge_book(book, db_path=db_path, use_llm=True, refresh=True)
                self.assertEqual(m_llm.call_count, 1)
                self.assertEqual(res2[("n1", "n2")]["model"], "group/auto-ds")

            # Offline --no-llm mode gracefully uses cache
            res3 = branch_judger.judge_book(book, db_path=db_path, use_llm=False)
            self.assertEqual(res3[("n1", "n2")]["merge_mode"], "merge_diff")

    def test_nway_fuzzy_inline_diff_and_short_cg_window_and_epub(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            img1 = td_path / "cg1.png"
            img2 = td_path / "cg2.png"
            img1.write_bytes(TINY_PNG)
            img2.write_bytes(TINY_PNG)

            # Build a synthetic book testing:
            # 1) 3-way inline bubble (b1, b2, b3) with translator fuzzy wording diffs
            # 2) Cross-branch subsequent node dedup (s1 vs s2 pure retranslation, s1b vs s2b partial diff + unique CG)
            # 3) Short-window (<80 records) CG anti-spam in m1 -> m2, and re-render after >80 records in m3
            base_lines = [
                _rec("走在与平常不同的回家路上。"),
                _rec("穿过陌生的道路，渐渐接近了远野的宅邸。"),
                _rec("周围的风景，也并非完全陌生。"),
                _rec("劳您久等了，欢迎回家。", speaker="琥珀"),
                _rec("夕阳西下，庭院被染成一片绯红。"),
                _rec("我深吸一口气，迈步走向玄关。"),
                _rec("门厅里传来轻快的脚步声。"),
                _rec("「哥哥，你终于回来了。」", speaker="秋叶"),
                _rec("客厅里的时钟滴答作响。"),
                _rec("晚风吹过窗帘，带来淡淡花香。"),
            ]
            b1_recs = list(base_lines)
            b2_recs = [
                _rec("走在和平常不一样的归途上。"),
                _rec("穿过不熟悉的街道，逐渐靠近远野家的大宅。"),
                _rec("周围的景色，也并非完全不熟悉。"),
                _rec("劳您久候了，欢迎您回来。", speaker="琥珀"),
                _rec("夕阳西斜，庭院被染得一片通红。"),
                _rec("【分支二专属】就在这时，院子角落的黑猫突然喵了一声。"),
                _rec("【分支二专属】我忍不住停下脚步多看了它两眼。"),
                _rec("我深吸一口气，迈步走进玄关。"),
                _rec("门厅中传来轻快的小碎步声。"),
                _rec("「兄长大人，您终于回来了。」", speaker="秋叶"),
                _rec("客厅的挂钟滴答响着。"),
                _rec("夜风拂过窗帘，送来阵阵清香。"),
            ]
            b3_recs = [
                _rec("走在与平时迥异的回家路上。"),
                _rec("穿行于陌生小径，慢慢逼近远野宅邸。"),
                _rec("周遭风景倒也不是全然陌生。"),
                _rec("让您久等了，欢迎回家。", speaker="琥珀"),
                _rec("残阳如血，庭院浸染在一片绯红里。"),
                _rec("我长舒一口气，踏步走向大门。"),
                _rec("门厅内响起轻盈的脚步声。"),
                _rec("「哥哥，终于回来了呢。」", speaker="秋叶"),
                _rec("客厅里的老座钟滴答走动。"),
                _rec("晚风掠过窗纱，带来了浅浅花香。"),
                _rec("【分支三专属】走廊尽头忽然闪过一抹白色的身影。"),
            ]

            # Cross-branch multi-node bubble: fork2 -> (s1 -> s1_tail -> join2, s2 -> s2_tail -> join2)
            # s1 & s2 have partial diff + shared CG + unique CG in s2
            # s1_tail & s2_tail are pure retranslation (0 substantive diff)
            s1_recs = [
                {"kind": "image", "asset_id": "a_shared", "group_id": "g_shared", "src": str(img1), "caption": "宅邸大门"},
                _rec("推开沉重的木门，大厅静谧无声。"),
                _rec("水晶吊灯散发出柔和的暖光。"),
                _rec("墙上挂着一幅年代久远的油画。"),
                _rec("我沿着红毯慢慢向前走去。"),
            ]
            s2_recs = [
                {"kind": "image", "asset_id": "a_shared", "group_id": "g_shared", "src": str(img1), "caption": "宅邸大门"},
                _rec("推开厚重的木门，大厅里悄无声息。"),
                _rec("水晶吊灯洒下柔和温暖的光芒。"),
                _rec("【独有新增剧情】壁炉旁边竟然站着一名陌生的金发少女。"),
                _rec("【独有新增剧情】她微笑着向我微微颔首。"),
                {"kind": "image", "asset_id": "a_uniq", "group_id": "g_uniq", "src": str(img2), "caption": "金发少女"},
                _rec("墙面悬挂着一幅年代古老的油画。"),
                _rec("我顺着红色地毯缓缓往前走。"),
            ]
            s1_tail_recs = [_rec(f"纯重译测试句{i}：晚餐的红茶已经沏好了。") for i in range(6)]
            s2_tail_recs = [_rec(f"纯重译测试句{i}：晚饭的红茶早就泡好了。") for i in range(6)]

            # Short-window CG test: m1 has g_win, m2 (<80 recs) repeats g_win, m3 (>80 recs) repeats g_win
            m1_recs = [
                {"kind": "image", "asset_id": "a_shared", "group_id": "g_shared", "src": str(img1), "caption": "宅邸大门"},
                _rec("夜幕降临，大宅陷入沉睡。"),
            ]
            m2_recs = [
                {"kind": "image", "asset_id": "a_shared", "group_id": "g_shared", "src": str(img1), "caption": "宅邸大门"},
            ] + [_rec(f"长段过渡旁白第{i}行，月亮悄然爬上树梢。") for i in range(85)]
            m3_recs = [
                {"kind": "image", "asset_id": "a_shared", "group_id": "g_shared", "src": str(img1), "caption": "宅邸大门"},
                _rec("黎明时分，大门再次映入眼帘。"),
            ]

            book = {
                "book_id": "syn-nway",
                "title": "合成树状差分测试",
                "engine": "synthetic",
                "entry_node": "start",
                "config": {"long_fork_chars": 5000},
                "assets": [
                    {"asset_id": "a_shared", "group_id": "g_shared", "variant_idx": 0, "rel_path": str(img1), "caption": "宅邸大门"},
                    {"asset_id": "a_uniq", "group_id": "g_uniq", "variant_idx": 0, "rel_path": str(img2), "caption": "金发少女"},
                ],
                "nodes": {
                    "start": {"title": "序章", "node_type": "scene", "char_count": 20, "records": [_rec("序章开始。")]},
                    "b1": {"title": "归途路线A", "node_type": "scene", "char_count": 200, "records": b1_recs},
                    "b2": {"title": "归途路线B", "node_type": "scene", "char_count": 240, "records": b2_recs},
                    "b3": {"title": "归途路线C", "node_type": "scene", "char_count": 220, "records": b3_recs},
                    "fork2": {"title": "玄关抉择", "node_type": "scene", "char_count": 20, "records": [_rec("站在大门前。")]},
                    "s1": {"title": "大厅探索A", "node_type": "scene", "char_count": 100, "records": s1_recs},
                    "s2": {"title": "大厅探索B", "node_type": "scene", "char_count": 150, "records": s2_recs},
                    "s1_tail": {"title": "茶室A", "node_type": "scene", "char_count": 120, "records": s1_tail_recs},
                    "s2_tail": {"title": "茶室B", "node_type": "scene", "char_count": 120, "records": s2_tail_recs},
                    "m1": {"title": "入夜", "node_type": "scene", "char_count": 30, "records": m1_recs},
                    "m2": {"title": "深夜巡逻", "node_type": "scene", "char_count": 1500, "records": m2_recs},
                    "m3": {"title": "结局", "node_type": "end_true", "char_count": 30, "records": m3_recs},
                },
                "edges": [
                    {"src_node": "start", "dst_node": "b1", "order_idx": 0, "choice_text": "走大路"},
                    {"src_node": "start", "dst_node": "b2", "order_idx": 1, "choice_text": "走小巷"},
                    {"src_node": "start", "dst_node": "b3", "order_idx": 2, "choice_text": "绕远路"},
                    {"src_node": "b1", "dst_node": "fork2", "order_idx": 0},
                    {"src_node": "b2", "dst_node": "fork2", "order_idx": 0},
                    {"src_node": "b3", "dst_node": "fork2", "order_idx": 0},
                    {"src_node": "fork2", "dst_node": "s1", "order_idx": 0, "choice_text": "直接进门"},
                    {"src_node": "fork2", "dst_node": "s2", "order_idx": 1, "choice_text": "敲门再进"},
                    {"src_node": "s1", "dst_node": "s1_tail", "order_idx": 0},
                    {"src_node": "s2", "dst_node": "s2_tail", "order_idx": 0},
                    {"src_node": "s1_tail", "dst_node": "m1", "order_idx": 0},
                    {"src_node": "s2_tail", "dst_node": "m1", "order_idx": 0},
                    {"src_node": "m1", "dst_node": "m2", "order_idx": 0},
                    {"src_node": "m2", "dst_node": "m3", "order_idx": 0},
                ],
            }

            judgments = {
                ("b1", "b2"): {"merge_mode": "merge_diff", "same_source": True},
                ("b1", "b3"): {"merge_mode": "merge_diff", "same_source": True},
                ("s1", "s2"): {"merge_mode": "merge_diff", "same_source": True},
                ("s1_tail", "s2_tail"): {"merge_mode": "merge_diff", "same_source": True},
            }

            records, report = graph_compile.compile_book(book, db_path=None, use_llm=False, judgments=judgments)
            gs = report["gallery_stats"]

            # 1) N-way merge + cross-branch dedup stats
            self.assertEqual(report["duplicate_emissions"], 0)
            self.assertEqual(report["coverage_pct"], 100.0)
            self.assertGreaterEqual(gs["merged_nodes"], 4)  # b2, b3, s2, s2_tail
            self.assertGreater(gs["deduped_records"], 20)
            self.assertGreaterEqual(gs["short_window_cg_refs"], 1)

            texts = [r.get("text") or "" for r in records]
            # Fuzzy-matched line from b1 kept once, retranslations in b2/b3 NOT duplicated
            self.assertEqual(sum(1 for t in texts if "劳您久等了" in t), 1)
            self.assertEqual(sum(1 for t in texts if "劳您久候了" in t), 0)
            self.assertEqual(sum(1 for t in texts if "让您久等了" in t), 0)
            # Genuine new lines in b2 and b3 preserved
            self.assertTrue(any("黑猫突然喵了一声" in t for t in texts))
            self.assertTrue(any("白色的身影" in t for t in texts))

            # Cross-branch s2 keeps unique plot & unique CG, skips s1 shared lines
            self.assertTrue(any("金发少女" in t for t in texts))
            self.assertEqual(sum(1 for t in texts if "水晶吊灯散发出柔和的暖光" in t), 1)
            self.assertEqual(sum(1 for t in texts if "水晶吊灯洒下柔和温暖的光芒" in t), 0)

            # Pure retranslation s2_tail collapses to 1-line zero-diff notice
            self.assertTrue(any("无新增差分" in t for t in texts))
            self.assertEqual(sum(1 for t in texts if "晚饭的红茶早就泡好了" in t), 0)

            # Short-window CG anti-spam fires for m2 (<80 recs after m1) and re-renders at m3 (>80 recs)
            self.assertTrue(any("【配图同前：宅邸大门】" in t for t in texts))
            # Unique CG in s2 was rendered inline (plus gallery)
            body_imgs = [
                r for r in records
                if r.get("kind") == "image" and r.get("asset_id") == "a_uniq"
            ]
            self.assertEqual(len(body_imgs), 2)  # 1 inline + 1 in CG gallery

            # 2) Build EPUB and validate 0 errors
            epub_path = td_path / "syn.epub"
            body, status = emit.normalise(records)
            make_epub.build(body + status, epub_path, title=book["title"])
            problems = validate_epub.check(epub_path)
            self.assertEqual(problems, [], f"EPUB validation errors: {problems}")

    def test_diff_hunk_merge_and_llm_synonym_filter_and_cache(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "hunk_cache.sqlite"
            db = StoryGraphDB(db_path)

            # Base node vs variant node:
            # - Lines 0-1: equal
            # - Line 2: synonymous replace A
            # - Lines 3-4: 2 shared lines (<= 4) -> merged with line 2 & line 5
            # - Line 5: synonymous replace B
            # - Lines 6-13: 8 shared lines (> 4) -> keeps next diff separate
            # - Line 14: genuine plot diff 1
            # - Lines 15-16: 2 shared lines (<= 4) -> merged with genuine plot diff 2
            # - Line 17: genuine plot diff 2
            # - Lines 18-25: 8 shared lines (> 4) -> keeps next diff separate
            # - Line 26: genuine plot diff 3
            base_recs = [
                _rec("清晨的阳光透过窗帘照进房间。"),
                _rec("我揉了揉眼睛，坐起身来。"),
                _rec("桌上放着一杯刚沏好的热红茶。"),
                _rec("走廊外传来轻快的脚步声。"),
                _rec("门被轻轻地敲响了三下。"),
                _rec("「早安，兄长大人。」", speaker="秋叶"),
            ] + [_rec(f"共同日常过渡第{i}句，微风吹过庭院的树梢。") for i in range(8)] + [
                _rec("「今天我打算去商店街买些日用品。」", speaker="秋叶"),
                _rec("客厅里的时钟刚好指向九点整。"),
                _rec("窗外的麻雀叽叽喳喳地叫着。"),
                _rec("「顺便帮您带一份早报回来吧。」", speaker="秋叶"),
            ] + [_rec(f"共同后续过渡第{i}句，阳光渐渐变得温暖。") for i in range(8)] + [
                _rec("说完，她便转身走向玄关。"),
            ]

            var_recs = [
                _rec("清晨的阳光透过窗帘照进房间。"),
                _rec("我揉了揉眼睛，坐起身来。"),
                _rec("木桌上摆着一盏刚泡好的热红茶。"),
                _rec("走廊外传来轻快的脚步声。"),
                _rec("门被轻轻地敲响了三下。"),
                _rec("「早上好，哥哥。」", speaker="秋叶"),
            ] + [_rec(f"共同日常过渡第{i}句，微风吹过庭院的树梢。") for i in range(8)] + [
                _rec("「今天我改变主意，决定不去街上了，我要去地下室调查。」", speaker="秋叶"),
                _rec("客厅里的时钟刚好指向九点整。"),
                _rec("窗外的麻雀叽叽喳喳地叫着。"),
                _rec("「那里昨晚传出了奇怪的金属摩擦声。」", speaker="秋叶"),
            ] + [_rec(f"共同后续过渡第{i}句，阳光渐渐变得温暖。") for i in range(8)] + [
                _rec("话音未落，她神色凝重地拔出了防身短刀。"),
            ]

            db.replace_book(
                book_id="hunk-test",
                title="差分块合并与同义过滤测试",
                entry_node="entry",
                nodes={
                    "entry": {"title": "开端", "records": [_rec("开始。")]},
                    "pre_a": {"title": "路线A前置", "records": [_rec("走上左边的大路。")]},
                    "pre_b": {"title": "路线B前置", "records": [_rec("走上右边的小路。")]},
                    "base": {"title": "基准幕", "records": base_recs},
                    "var": {"title": "变体幕", "records": var_recs},
                    "end": {"title": "尾声", "node_type": "end_true", "records": [_rec("结束。")]},
                },
                edges=[
                    {"src_node": "entry", "dst_node": "pre_a", "choice_text": "路线A"},
                    {"src_node": "entry", "dst_node": "pre_b", "choice_text": "路线B"},
                    {"src_node": "pre_a", "dst_node": "base"},
                    {"src_node": "pre_b", "dst_node": "var"},
                    {"src_node": "base", "dst_node": "end"},
                    {"src_node": "var", "dst_node": "end"},
                ],
            )
            book = db.load_book("hunk-test")

            # Verify adjacent hunk merging directly first:
            # Expect 3 merged hunks before LLM filtering:
            # id=0 (lines 2..5 merged across 2 shared lines),
            # id=1 (lines 14..17 merged across 2 shared lines),
            # id=2 (line 26).
            mock_cfg = {"base_url": "http://127.0.0.1:3425", "api_key": "k", "model": "auto/ds"}
            mock_resp = {
                "model": "auto/ds",
                "choices": [{
                    "message": {
                        "content": json.dumps({
                            "results": [
                                {"id": 0, "same_meaning": True},
                                {"id": 1, "same_meaning": False},
                                {"id": 2, "same_meaning": False},
                            ]
                        })
                    }
                }],
            }
            judgments = {("base", "var"): {"merge_mode": "merge_diff", "same_source": True}}

            with mock.patch.object(branch_judger, "discover_magpie_config", return_value=mock_cfg), \
                 mock.patch.object(branch_judger, "_post_chat_completion", return_value=mock_resp) as m_post:
                records, report = graph_compile.compile_book(
                    book, db_path=db_path, use_llm=True, judgments=judgments
                )
                # Single batch LLM call for (base, var) with 3 merged hunks
                self.assertEqual(m_post.call_count, 1)

            # Synonymous merged block (id=0) was dropped; genuine merged block (id=1) & (id=2) kept
            texts = [r.get("text") or "" for r in records]
            self.assertFalse(any("木桌上摆着一盏" in t for t in texts))
            self.assertTrue(any("去地下室调查" in t for t in texts))
            self.assertTrue(any("防身短刀" in t for t in texts))
            # Nearby genuine diff hunks merged across 2 bridging lines -> bridging lines kept inside hunk
            self.assertTrue(any("奇怪的金属摩擦声" in t for t in texts))
            # Lightweight separator used between the two remaining true diff hunks
            diff_seps = [r for r in records if r.get("kind") == "section" and r.get("role") == "diff_sep"]
            self.assertEqual(len(diff_seps), 1)
            self.assertEqual(diff_seps[0]["text"], "· · ·")
            self.assertFalse(any("后续差分片段" in t for t in texts))

            # Verify SQLite diff_hunk_judgments cache hit -> 0 LLM calls on second run
            cached = db.load_diff_hunk_judgments("hunk-test")
            self.assertEqual(len(cached), 3)
            with mock.patch.object(branch_judger, "discover_magpie_config", return_value=mock_cfg), \
                 mock.patch.object(branch_judger, "_post_chat_completion") as m_post2:
                records2, _ = graph_compile.compile_book(
                    book, db_path=db_path, use_llm=True, judgments=judgments
                )
                m_post2.assert_not_called()
            self.assertEqual(len(records), len(records2))

            # Verify replace_book preserves diff_hunk_judgments when base_node & var_node remain
            db.replace_book(
                book_id="hunk-test",
                title="差分块合并与同义过滤测试",
                entry_node="entry",
                nodes=book["nodes"],
                edges=book["edges"],
            )
            self.assertEqual(len(db.load_diff_hunk_judgments("hunk-test")), 3)

            # Build EPUB and verify <p class="diff-sep"> renders cleanly with 0 validation errors
            epub_path = Path(td) / "hunk.epub"
            body, status = emit.normalise(records)
            make_epub.build(body + status, epub_path, title=book["title"])
            self.assertEqual(validate_epub.check(epub_path), [])
            with zipfile.ZipFile(epub_path) as zf:
                xhtml_all = "\n".join(
                    zf.read(n).decode("utf-8")
                    for n in zf.namelist()
                    if n.startswith("OEBPS/chap") and n.endswith(".xhtml")
                )
                self.assertIn('<p class="diff-sep">· · ·</p>', xhtml_all)

    def test_superset_unlock_gate_folding_and_jump_only_epub(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            # Topology:
            # start -> gate1 (empty hub, conditional edges):
            #   gate1 -> f201 (condition="好感度>=2", superset with 3 choices: f38, f39, f202)
            #   gate1 -> gate2 (nested empty hub):
            #     gate2 -> f37 (condition="好感度>=1", subset with 2 choices: f38, f39)
            #     gate2 -> f36 (condition="默认", subset with 1 edge -> f40, while f38 -> f40)
            # Plus a short bubble with a zero-body jump branch back to f40 after f40 is emitted.
            shared_prompt = [
                _rec("站在分岔路口，必须决定今晚的去向。"),
                _rec("月光洒在安静的走廊上。"),
            ]
            book = {
                "book_id": "superset-gate",
                "title": "超集解锁门与单行跳转测试",
                "engine": "synthetic",
                "entry_node": "start",
                "config": {"long_fork_chars": 5000},
                "nodes": {
                    "start": {"title": "序章", "node_type": "scene", "char_count": 20, "records": [_rec("夜幕降临。")]},
                    "gate1": {"title": "判定门1", "node_type": "hub", "char_count": 0, "records": []},
                    "gate2": {"title": "判定门2", "node_type": "hub", "char_count": 0, "records": []},
                    "f201": {"title": "客厅抉择(全)", "node_type": "scene", "char_count": 40, "records": list(shared_prompt)},
                    "f37": {"title": "客厅抉择(中)", "node_type": "scene", "char_count": 40, "records": list(shared_prompt)},
                    "f36": {"title": "客厅抉择(简)", "node_type": "scene", "char_count": 40, "records": list(shared_prompt)},
                    "f38": {"title": "回房间休息", "node_type": "scene", "char_count": 30, "records": [_rec("我回到房间休息。")]},
                    "f39": {"title": "去庭院散步", "node_type": "scene", "char_count": 30, "records": [_rec("我在庭院中散步。")]},
                    "f202": {"title": "前往地下室", "node_type": "scene", "char_count": 30, "records": [_rec("我推开了地下室的铁门。")]},
                    "f40": {"title": "次日清晨", "node_type": "scene", "char_count": 30, "records": [_rec("第二天清晨到来。")]},
                    "fork_post": {"title": "晨间抉择", "node_type": "scene", "char_count": 20, "records": [_rec("早餐前做点什么？")]},
                    "post_a": {"title": "看报纸", "node_type": "scene", "char_count": 20, "records": [_rec("翻看早报。")]},
                    "post_b": {"title": "再睡一会", "node_type": "scene", "char_count": 0, "records": []},
                    "end": {"title": "终章", "node_type": "end_true", "char_count": 20, "records": [_rec("故事告一段落。")]},
                },
                "edges": [
                    {"src_node": "start", "dst_node": "gate1", "order_idx": 0},
                    {"src_node": "gate1", "dst_node": "f201", "order_idx": 0, "condition": "好感度>=2"},
                    {"src_node": "gate1", "dst_node": "gate2", "order_idx": 1, "condition": "其他"},
                    {"src_node": "gate2", "dst_node": "f37", "order_idx": 0, "condition": "好感度>=1"},
                    {"src_node": "gate2", "dst_node": "f36", "order_idx": 1, "condition": "默认"},
                    {"src_node": "f201", "dst_node": "f38", "order_idx": 0, "choice_text": "回房间"},
                    {"src_node": "f201", "dst_node": "f39", "order_idx": 1, "choice_text": "去庭院"},
                    {"src_node": "f201", "dst_node": "f202", "order_idx": 2, "choice_text": "去地下室"},
                    {"src_node": "f37", "dst_node": "f38", "order_idx": 0, "choice_text": "回房间"},
                    {"src_node": "f37", "dst_node": "f39", "order_idx": 1, "choice_text": "去庭院"},
                    {"src_node": "f36", "dst_node": "f40", "order_idx": 0},
                    {"src_node": "f38", "dst_node": "f40", "order_idx": 0},
                    {"src_node": "f39", "dst_node": "f40", "order_idx": 0},
                    {"src_node": "f202", "dst_node": "f40", "order_idx": 0},
                    {"src_node": "f40", "dst_node": "fork_post", "order_idx": 0},
                    {"src_node": "fork_post", "dst_node": "post_a", "order_idx": 0, "choice_text": "看报纸"},
                    {"src_node": "fork_post", "dst_node": "post_b", "order_idx": 1, "choice_text": "回房间重看"},
                    {"src_node": "post_a", "dst_node": "end", "order_idx": 0},
                    {"src_node": "post_b", "dst_node": "f38", "order_idx": 0},
                ],
            }

            judgments = {
                ("f201", "f37"): {"merge_mode": "merge_diff", "same_source": True},
                ("f201", "f36"): {"merge_mode": "merge_diff", "same_source": True},
            }

            records, report = graph_compile.compile_book(
                book, db_path=None, use_llm=False, judgments=judgments
            )
            self.assertEqual(report["coverage_pct"], 100.0)
            self.assertEqual(report["duplicate_emissions"], 0)
            # gate1, gate2, f37, f36 collapsed -> superset_collapsed == 4
            self.assertEqual(report["superset_collapsed"], 4)

            texts = [r.get("text") or "" for r in records]
            # Outer gate conditional wrapper collapsed -> no "条件分支开始"
            self.assertFalse(any("条件分支开始" in t for t in texts))
            # Superset f201 emitted directly once, with unlock hint on gated option
            self.assertEqual(sum(1 for t in texts if "站在分岔路口" in t), 1)
            self.assertTrue(any("去地下室（好感度>=2）" in t for t in texts))

            # Single-line jump_only records (no two-line jump_note + link spam)
            self.assertFalse(any("【剧情合流至" in t for t in texts))
            jump_only_recs = [r for r in records if r.get("role") == "jump_only"]
            self.assertGreaterEqual(len(jump_only_recs), 1)

            # Build EPUB and verify HTML rendering + 0 validation errors
            epub_path = td_path / "gate.epub"
            body, status = emit.normalise(records)
            make_epub.build(body + status, epub_path, title=book["title"])
            problems = validate_epub.check(epub_path)
            self.assertEqual(problems, [], f"EPUB validation errors: {problems}")

            with zipfile.ZipFile(epub_path) as zf:
                xhtml_all = "\n".join(
                    zf.read(n).decode("utf-8")
                    for n in zf.namelist()
                    if n.startswith("OEBPS/chap") and n.endswith(".xhtml")
                )
                # jump_only renders as single <p class="jump"> with <a>, never duplicated
                self.assertIn('<p class="jump"', xhtml_all)
                self.assertNotIn("jump-note", xhtml_all)
                # Style CSS includes p.diff-sep
                css = zf.read("OEBPS/style.css").decode("utf-8")
                self.assertIn("p.diff-sep", css)


if __name__ == "__main__":
    unittest.main(verbosity=2)
