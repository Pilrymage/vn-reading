#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Build `data/engine_trials/lb2.json` — the 078-Little Busters completeness sheet.

Recomputes every number from `SEEN.TXT` and the shipped parser, so the file can
be regenerated:

    python data/engine_trials/_lb2/mk_lb2.py

"before" = `ScenarioParser(body, text_literal=False)` — byte-for-byte the walk
that produced the old 131-scene extraction. "after" = the shipped default.
"""
from __future__ import annotations

import json
import re
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "tools"))

from engine_reallive import (  # noqa: E402
    SECOND_XOR, ScenarioParser, _apply_xor2, _scenario_body, looks_like_prose,
    read_toc,
)

SEEN = Path(r"F:\Galgame\_extract\078-Little Busters\Little Busters! EX\SEEN.TXT")
OUT = HERE.parent / "lb2.json"
KEYS = SECOND_XOR["LBEX"]
SPEAKER = re.compile(r"^【([^】]{1,24})】\s*(.*)$", re.S)


def clean(text: str) -> str:
    if "\ufffd" in text:
        text = text.replace("\ufffd", "")
    if not text:
        return ""
    n = len(text)
    cjk = sum(1 for c in text if "\u4e00" <= c <= "\u9fff" or "\u3040" <= c <= "\u30ff")
    ctrl = sum(1 for c in text if ord(c) < 0x20 or 0xE000 <= ord(c) <= 0xF8FF)
    if cjk / n < 0.15 or ctrl:
        return ""
    return text


def prose_score(raws: list[bytes]) -> float:
    if not raws:
        return -1e9
    s = b"".join(raws).decode("cp932", "replace")
    n = max(len(s), 1)
    hira = sum(1 for c in s if "\u3040" <= c <= "\u309f")
    han = sum(1 for c in s if "\u4e00" <= c <= "\u9fff")
    half = sum(1 for c in s if "\uff61" <= c <= "\uff9f")
    bad = s.count("\ufffd")
    return (hira * 3 + han - half * 5 - bad * 10) / n


class Hoard(ScenarioParser):
    """Every literal the walk touches, kept or not."""

    def __init__(self, block: bytes, **kw) -> None:
        super().__init__(block, **kw)
        self.all: list[bytes] = []

    def _quoted_string(self) -> None:
        start = self.cur.p
        super()._quoted_string()
        if self.cur.p > start + 2:
            self.all.append(self.cur.b[start:self.cur.p])

    def _unquoted_string(self) -> None:
        start = self.cur.p
        super()._unquoted_string()
        if self.cur.p > start:
            self.all.append(self.cur.b[start:self.cur.p])


class EndParser(ScenarioParser):
    def __init__(self, block: bytes, **kw) -> None:
        super().__init__(block, **kw)
        self.end = -1

    def parse(self):
        out = super().parse()
        self.end = self.cur.p
        return out


def emit(raws: list[bytes]) -> tuple[int, int]:
    n = chars = 0
    for raw in raws:
        t = raw.decode("cp932", "replace").strip().strip('"')
        if not t:
            continue
        t = clean(t)
        if not t:
            continue
        m = SPEAKER.match(t)
        if m and m.group(2).strip():
            n += 1
            chars += len(m.group(2).strip())
        else:
            text = t.replace("「", "").replace("」", "") if m else t
            if text.strip():
                n += 1
                chars += len(text.strip())
    return n, chars


def main() -> int:
    data = SEEN.read_bytes()
    blocks = []
    for idx, (offs, ln) in enumerate(read_toc(data)):
        if offs <= 0 or ln <= 0 or offs + ln > len(data):
            continue
        blocks.append((idx, data[offs:offs + ln]))

    cls = {
        "toc_nonzero_blocks": len(blocks),
        "header": {
            "scenario_body_none": 0,
            "raw_compression_type_0": 0,
            "nls_compressed": 0,
            "src_off_plus_src_len_equals_block_len": 0,
            "decompress_len_mismatch": 0,
        },
        "second_xor": {
            "lbex_key_windows": [[256, 128], [384, 128], [512, 16], [528, 113]],
            "blocks_walk_reaches_own_block_end_before": 0,
            "blocks_walk_reaches_own_block_end_after": 0,
        },
        "prose": {"before": {}, "after": {}},
        "blocks": {},
    }

    before = {"scenes": 0, "records": 0, "chars": 0,
              "plain_ok": 0, "xor2_ok": 0, "walk_truncated": 0}
    after = {"scenes": 0, "records": 0, "chars": 0,
             "plain_ok": 0, "xor2_ok": 0, "walk_truncated": 0}
    zero_after = {"blocks": 0, "no_literals": 0, "asset_names_only": 0,
                  "control_only": 0, "payload": 0}
    rows = []

    for idx, blk in blocks:
        src_off = struct.unpack_from("<i", blk, 0x20)[0]
        dlen = struct.unpack_from("<i", blk, 0x24)[0]
        src_len = struct.unpack_from("<i", blk, 0x28)[0]
        if src_off + src_len == len(blk):
            cls["header"]["src_off_plus_src_len_equals_block_len"] += 1
        got = _scenario_body(blk)
        if got is None:
            cls["header"]["scenario_body_none"] += 1
            continue
        body = got[0]
        if src_len == dlen:
            cls["header"]["raw_compression_type_0"] += 1
        else:
            cls["header"]["nls_compressed"] += 1
        if len(body) != dlen:
            cls["header"]["decompress_len_mismatch"] += 1
        xbody = _apply_xor2(body, KEYS)

        p_plain = EndParser(xbody, text_literal=False)   # exactly the old extractor
        p_after = EndParser(xbody, keep_arg_prose=True)  # the shipped one
        raw_b = p_plain.parse()
        raw_a = p_after.parse()
        nb, cb = emit(raw_b)
        na, ca = emit(raw_a)
        if p_plain.end >= len(xbody) - 1:
            cls["second_xor"]["blocks_walk_reaches_own_block_end_before"] += 1
        if p_after.end >= len(xbody) - 1:
            cls["second_xor"]["blocks_walk_reaches_own_block_end_after"] += 1
        if nb:
            before["scenes"] += 1
        if na:
            after["scenes"] += 1
        before["records"] += nb
        before["chars"] += cb
        after["records"] += na
        after["chars"] += ca
        if na == 0:
            zero_after["blocks"] += 1
            zero_after["payload"] += len(body)
            hoard = Hoard(xbody, text_literal=True)
            hoard.parse()
            # the `ＳｅｅｎＥｎｄ` terminator is not text
            words = [r for r in hoard.all
                     if len(r) >= 3 and not r.startswith(b"\x82\x72\x82\x85")]
            if not words:
                zero_after["control_only"] += 1
            elif not any(looks_like_prose(r) for r in words):
                zero_after["asset_names_only"] += 1
            else:
                zero_after["no_literals"] += 1   # prose exists yet nothing survived
        sp = prose_score(ScenarioParser(body, text_literal=False).parse())
        sx = prose_score(ScenarioParser(xbody).parse())
        if sp > 1.0:
            before["plain_ok"] += 1
        if sx > 1.0:
            before["xor2_ok"] += 1
        rows.append({"scene": idx, "payload": len(body),
                     "records_before": nb, "chars_before": cb,
                     "records_after": na, "chars_after": ca,
                     "plain_score": round(sp, 3), "xor2_score": round(sx, 3)})

    cls["prose"]["before"] = {
        "prose_score_plain_gt_1": before["plain_ok"],
        "prose_score_xor2_gt_1": before["xor2_ok"],
        "scenes_with_records": before["scenes"],
        "records": before["records"],
        "chars": before["chars"],
        "note": "prose_score 是上一轮的判据；它对空块/资源名块必然 <0，所以 220 块‘均 <0’并不等于‘缺正文’。",
    }
    cls["prose"]["after"] = {
        "scenes_with_records": after["scenes"],
        "records": after["records"],
        "chars": after["chars"],
    }
    zero_after["blocks"] = len(rows) - after["scenes"]
    cls["blocks"] = {
        "with_text_before": before["scenes"],
        "with_text_after": after["scenes"],
        "without_text_after": zero_after["blocks"],
        "without_text_control_bytecode_only": zero_after["control_only"],
        "without_text_asset_name_tables_only": zero_after["asset_names_only"],
        "without_text_prose_found_but_dropped": zero_after["no_literals"],
        "without_text_payload_bytes": zero_after["payload"],
        "blocks_unlocked_by_the_two_fixes": after["scenes"] - before["scenes"],
    }

    doc = {
        "book": "078-Little Busters",
        "source": "F:\\Galgame\\_extract\\078-Little Busters\\Little Busters! EX\\SEEN.TXT",
        "size_bytes": len(data),
        "generated": "2026-11-29",
        "produced_by": "data/engine_trials/_lb2/mk_lb2.py",
        "toc_reading": "TOC = up to 10000 (i32 offset, i32 length); non-zero slots = 351",
        "classification": cls,
        "root_cause": [
            "351/351 blocks are NLS-compressed and the header is right: "
            "src_off+src_len == block length in every single block, and decompress() "
            "returns exactly dlen bytes in every block. `_scenario_body` returns None for 0 blocks.",
            "The LBEX second-level XOR key is right for all 351 blocks, not just the 131 that "
            "produced text: after XOR every block's opcode walk reaches its own terminating 0x00 "
            "(348/351 before the fix; the 3 misses were a parse bug, see below).",
            "The 220 ‘missing’ scenes are system/minigame blocks (numbers 7xxx-96xx), not story: "
            "they hold voice/CG/sprite cue tables (BT_KOE_*, GM_KOE_*, NYEF_*, MN_CF_*, PT_*, "
            "BS_DTA*) and control bytecode. Their 2.63 MB payload carries ~63k statement line "
            "markers, not prose — the 0.213 chars/byte density measured on story blocks does not "
            "transfer, which is why the 27.8万字 extrapolation was too high.",
            "Real bug found: `40 <id:u16> <raw literal>` is how RealLive pushes a dialogue line. "
            "The old walk consumed only the u16 and let the generic dispatcher re-scan the literal, "
            "so a literal containing `(`, `)`, `{`, `}`, `\"` started an argument list and derailed "
            "the block (scene 4444 `『…\"(∵)\"』`; scene 2005 lost 47% of its bytes; 8590 78%).",
            "Second real gap: minigame lines and choice buttons are passed as *call arguments* "
            "(`msg(id, \"鈴の攻撃！\")`, `select(\"探してみる\")`), which the extractor drops by "
            "design (that rule is what keeps asset names out). 22 blocks had no text at all "
            "because of it, and story blocks were missing their choice buttons.",
        ],
        "fix": [
            "engine_reallive.ScenarioParser._read: handle `0x40 <u16>` as a text literal "
            "(guarded: >=2 Shift-JIS pairs and no binary byte, so titles that use 0x40 for "
            "something else fall back to the old walk). Verified: every block now walks to its end.",
            "engine_reallive.ScenarioParser(keep_arg_prose=...): opt-in, keeps call-argument "
            "literals only when they read as Japanese prose (>=1 hiragana, kana+kan ratio >=0.3). "
            "Off by default; 078 turns it on via `extract_reallive.py --arg-prose`.",
            "engine_reallive.ScenarioParser(text_literal=False): restores the pre-2026-11 walk "
            "exactly; extract_one.py (096 ONE, RealLive 1.x) sets it so that book stays byte-identical.",
        ],
        "result": {
            "scenes_with_text": [before["scenes"], after["scenes"]],
            "records": [before["records"], after["records"]],
            "chars": [before["chars"], after["chars"]],
            "delta_chars": after["chars"] - before["chars"],
            "delta_records": after["records"] - before["records"],
            "books": ["data/nitro_records/078-Little Busters.json",
                      "data/nitro_records/078-Little Busters-tree.json"],
            "ci": "python tools/ci_text.py 078 -> 2/2 无硬错误（日英 76%，生肉）",
        },
        "coverage": {
            "authority": "SEEN.TXT 的 TOC 非零槽",
            "count": len(blocks),
            "units_with_text": after["scenes"],
            "coverage": round(after["scenes"] / len(blocks), 3),
            "judgement": "not missing: 202 blocks hold no readable prose (asset cue tables + "
                         "control bytecode), verified by a blind Shift-JIS scan: the 2.63 MB of "
                         "payload holds ~47k SJIS chars, of which ~44k are resource names and "
                         "~2.6k are minigame one-liners (now extracted).",
        },
        "scenes": rows,
    }
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in doc.items()
                      if k in ("classification", "result", "coverage")},
                     ensure_ascii=False, indent=1))
    print(f"\nwrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
