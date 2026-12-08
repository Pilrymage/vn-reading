#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""ONE ～輝く季節へ～（096）：场景清单 + 跳转图侦察（只读）。

产出一份 `data/engine_trials/struct_one.json`，给 `build_one_tree.py` 当证据用：

* 142 个 `g00\\SEEN####.TXT` 每个一行：场景号、字符串数、字数、说话人集合、
  日期标签、首尾两行、`goto` / `goto_on` / `goto_case` 的整数操作数
* 记录里出现的场景号（`section` 标签）与磁盘场景对账，确认平铺记录 = 场景物理顺序

跳转操作数是**同一个** Seen.txt TOC 的名字空间，所以这里的整数就是
`SEEN####.TXT` 的四位场景号 —— 这一点用「目标文件是否存在」直接验证。
"""
from __future__ import annotations

import json
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_reallive as RL  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
OUT = DATA / "engine_trials" / "struct_one.json"

ROOT = "096-One To the Radiant Season"
GAME = (Path(r"F:\Galgame\_extract\096-One To the Radiant Season")
        / "[980626][Tactics] ONE ～輝く季節へ～ 通常版")
G00 = GAME / "g00"

CJK = re.compile("[\u3040-\u30ff\u4e00-\u9fff]")
DATE = re.compile(r"^\d{1,2}月\d{1,2}日$")
SPEAKER = re.compile(r'^【"?(?P<name>[^"】]{1,16})"?】')
SCENE_RE = re.compile(r"^SEEN(\d{4})\.TXT$", re.I)
ASSET = re.compile(r"^[A-Za-z0-9_]{1,28}$")

# (module, func) 分组，抄自 engine_reallive.ScenarioParser._function_call
GOTO_I32 = {(0x01, 0x0000), (0x01, 0x0001), (0x01, 0x0002), (0x01, 0x0005),
            (0x01, 0x0006), (0x01, 0x0007), (0x01, 0x0010),
            (0x05, 0x0001), (0x05, 0x0002), (0x05, 0x0005), (0x05, 0x0006),
            (0x05, 0x0007)}
GOTO_ON = {(0x01, 0x0003), (0x01, 0x0008), (0x05, 0x0003), (0x05, 0x0008)}
GOTO_CASE = {(0x01, 0x0004), (0x01, 0x0009), (0x05, 0x0004), (0x05, 0x0009)}


class Probe(RL.ScenarioParser):
    """收全部字符串，同时记下每个控制调用的整数操作数。"""

    def __init__(self, block: bytes) -> None:
        super().__init__(block)
        self.in_select: list[bool] = []
        self._depth = 0
        self.calls: list[dict] = []

    # --- 文本层：不按 msg 函数过滤（老引擎的 msg 号不是 0x03/0x0070）
    def _is_msg_fn(self) -> bool:
        return True

    def _in_call(self) -> bool:
        return True

    def _select(self) -> None:
        self._depth += 1
        try:
            return super()._select()
        finally:
            self._depth -= 1

    def _mark(self) -> None:
        while len(self.in_select) < len(self.texts):
            self.in_select.append(self._depth > 0)

    def _quoted_string(self) -> None:
        super()._quoted_string()
        self._mark()

    def _unquoted_string(self) -> None:
        super()._unquoted_string()
        self._mark()

    # --- 控制层：与父类逐字节同序，只是把操作数留下来
    def _function_call(self) -> None:
        self.cur.u8()                       # type
        module = self.cur.u8()
        func = self.cur.u16()
        num_args = self.cur.u16()
        self.cur.u8()                       # overload
        self.module, self.func = module, func
        ops: list[int] = []
        if self._is_callable_goto():
            pass
        elif self.cur.peek() == 0x28:
            self._item_list(b"(", b")")
        if (module, func) in GOTO_I32:
            ops.append(self.cur.i32())
        elif (module, func) in GOTO_ON:
            if self.cur.u8() == 0x7B:
                for _ in range(num_args):
                    ops.append(self.cur.i32())
                if self.cur.peek() == 0x7D:
                    self.cur.u8()
        elif (module, func) in GOTO_CASE:
            if self.cur.u8() == 0x7B:
                while self.cur.peek() != 0x7D and not self.cur.eof():
                    if self.cur.u8() != 0x28:
                        break
                    self._item_list(b"(", b")", open_already_read=True)
                    ops.append(self.cur.i32())
                if self.cur.peek() == 0x7D:
                    self.cur.u8()
        elif module == RL.SELECT_MODULE:
            self._select()
        self.module = self.func = None
        if ops:
            self.calls.append({"module": module, "func": func, "ops": ops})


def pick_codec(raws: list[bytes]) -> str:
    blob = b"".join(raws)
    best, best_score = "cp932", -1e9
    for enc in ("cp932", "gbk"):
        s = blob.decode(enc, "replace")
        n = max(len(s), 1)
        hira = sum(1 for c in s if "\u3040" <= c <= "\u309f")
        han = sum(1 for c in s if "\u4e00" <= c <= "\u9fff")
        bad = s.count("\ufffd")
        score = (hira * 3 + han - bad * 8) / n
        if score > best_score:
            best, best_score = enc, score
    return best


def clean(raw: str) -> tuple[str, str]:
    s = re.sub("[\ue000-\uf8ff\ufffd]", "", raw).replace("\\", "").strip()
    sp = ""
    m = SPEAKER.match(s)
    if m:
        sp = m.group("name").strip().strip('"')
        s = s[m.end():]
    s = s.strip().strip('"').strip()
    if sp and (len(sp) > 12 or sp[0] in "{}[]$@"):
        sp = ""
    return sp, s


def read_scene(path: Path) -> dict:
    got = RL._scenario_body(path.read_bytes())
    if got is None:
        return {"num": -1, "raw": 0, "chars": 0, "lines": [], "calls": []}
    body = got[0]
    p = Probe(body)
    raws = p.parse()
    codec = pick_codec(raws)
    flags = p.in_select + [False] * (len(raws) - len(p.in_select))
    lines: list[dict] = []
    for i, r in enumerate(raws):
        sp, s = clean(r.decode(codec, "replace"))
        if not s or ASSET.match(s) or s.startswith(("Seen", "Ｓｅｅｎ")):
            continue
        if len(CJK.findall(s)) < 2:
            continue
        lines.append({"sel": bool(flags[i]) if i < len(flags) else False,
                      "sp": sp, "t": s})
    return {"num": -1, "raw": len(raws), "codec": codec, "chars": sum(len(x["t"]) for x in lines),
            "lines": lines, "calls": p.calls, "truncated": p.truncated,
            "bytecode_len": len(body)}


def main() -> int:
    files = sorted(G00.glob("*.TXT"))
    scenes = []
    for f in files:
        m = SCENE_RE.match(f.name)
        if not m:
            continue
        num = int(m.group(1))
        info = read_scene(f)
        info["num"] = num
        info["file"] = f.name
        lines = info.pop("lines")
        calls = info.pop("calls")
        speakers = sorted({x["sp"] for x in lines if x["sp"]})
        date = next((x["t"] for x in lines if DATE.match(x["t"])), "")
        info.update({
            "n_lines": len(lines),
            "speakers": speakers,
            "date": date,
            "head": [x["t"] for x in lines[:3]],
            "tail": [x["t"] for x in lines[-2:]],
            "choices": [x["t"] for x in lines if x["sel"]],
            "calls": calls,
            "targets": sorted({v for c in calls for v in c["ops"]}),
        })
        scenes.append(info)

    by_num = {s["num"]: s for s in scenes}
    # 跳转目标是不是场景号？用「目标文件存在」检验
    hit = tot = 0
    for s in scenes:
        for t in s["targets"]:
            tot += 1
            if t in by_num:
                hit += 1
    print(f"场景 {len(scenes)} 个；跳转操作数 {tot} 个，其中 {hit} 个能对上场景号")

    # 记录侧：section 原文就是场景号
    rec = json.loads((DATA / "nitro_records" / f"{ROOT}.json").read_text(encoding="utf-8"))
    rec_scenes, cur_part = [], ""
    for r in rec["records"]:
        if r["kind"] == "part":
            cur_part = r["text"]
        elif r["kind"] == "section":
            m = re.search(r"SEEN(\d{4})", r["text"])
            if m:
                rec_scenes.append({"num": int(m.group(1)), "label": r["text"],
                                   "part": cur_part, "date": r["text"].split(" · ")[-1]
                                   if " · " in r["text"] else ""})
    rec_nums = {x["num"] for x in rec_scenes}
    print(f"记录侧场景 {len(rec_scenes)} 个；磁盘有而记录无 "
          f"{sorted(set(by_num) - rec_nums)[:20]}；记录有而磁盘无 "
          f"{sorted(rec_nums - set(by_num))}")

    payload = {
        "root": ROOT,
        "game": str(GAME),
        "files": len(scenes),
        "graph_hits": {"targets": tot, "in_namespace": hit},
        "record_scenes": rec_scenes,
        "scenes": scenes,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"-> {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
