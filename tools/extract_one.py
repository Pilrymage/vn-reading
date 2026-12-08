#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""ONE ～輝く季節へ～（096，Tactics 1998 / RealLive 1.x）剧本抽取。

结论先行（本轮实测）：

* 根目录 `Seen.txt` 80000 字节是空的场景索引（`Reallive` + 10000 个全 0 的
  `(offset,length)`），**不是剧本**；
* 真正的剧本是 `g00\\SEEN####.TXT`：142 个文件，每个是**一个场景块**，
  头部 `+0x20/+0x24/+0x28` 三个 i32 就是 rlvm `Scenario` 的
  「码偏移 / 解压长度 / 存储长度」（如 SEEN0001：491+245=736=文件大小），
  所以 `engine_reallive._scenario_body()` 直接能解（NLS + 256 字节 XOR 掩码）；
* 解出来的字节码里，字符串已经由引擎拼成 `【"長森"】"「ほらぁ、起きなさいよーっ！」"`
  这种「说话人 + 台词」的形式；旁白则是裸串。老引擎的 msg 函数号不是
  RealLive 的 `module 0x03 / func 0x0070`，所以不能按那个过滤，只能收全部字符串
  再按「含假名/汉字」筛选；
* `Seen8211.TXT` / `Seen8221.TXT`（小写 Seen！）是**GBK 中文**，属于汉化补丁残留，
  单独按 gbk 解码并入同一序列。

产物：`data/nitro_records/096-One To the Radiant Season.json`
"""
from __future__ import annotations

import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_reallive as RL  # noqa: E402
from emit import write_book  # noqa: E402

ROOT = "096-One To the Radiant Season"
GAME = Path(r"F:\Galgame\_extract\096-One To the Radiant Season") \
    / "[980626][Tactics] ONE ～輝く季節へ～ 通常版"
G00 = GAME / "g00"

CJK = re.compile("[\u3040-\u30ff\u4e00-\u9fff]")
KANA = re.compile("[\u3040-\u30ff]")
HAN = re.compile("[\u4e00-\u9fff]")
# 引擎资源名：BGM06 / BG000 / se_xxx / music_chip / CGMZ32 / OMAKEmenu_chip
ASSET = re.compile(r"^[A-Za-z0-9_]{1,28}$")
# 场景号后两位的含义是「同一场景的不同分支变体」，这里只用于分段，不改写
SCENE_RE = re.compile(r"^seen(\d{4})\.txt$", re.I)
SPEAKER = re.compile(r'^【"?(?P<name>[^"】]{1,16})"?】')
DATE = re.compile(r"^\d{1,2}月\d{1,2}日$")
# PUA / 替换字符：0xF8xx 在 cp932 里落在私用区，是引擎填充
JUNK_CHARS = re.compile("[\ue000-\uf8ff\ufffd]")


class AllStrings(RL.ScenarioParser):
    """老引擎不做 msg 函数过滤：把 `( ... )` 里的字符串全收下来。

    同时记录每条字符串是否取自 `select()` 的参数表 —— 那就是玩家选项
    （实测 SEEN1000：素直に起きる / ねばる / いい加減起きる …）。
    """

    def __init__(self, block: bytes) -> None:
        # RealLive 1.x wraps each line in an extra pair of quotes, so the
        # `40 <id> <literal>` reader is turned off here to reproduce this book's
        # published segmentation byte for byte (engine_reallive, 2026-11).
        super().__init__(block, text_literal=False)
        self.in_select: list[bool] = []
        self._depth = 0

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


def scene_bytecode(path: Path) -> bytes | None:
    got = RL._scenario_body(path.read_bytes())
    return got[0] if got else None


def pick_codec(raws: list[bytes]) -> str:
    """按「整片字符串」判 cp932 还是 gbk（GBK 文件全是汉字，几乎没有假名）。"""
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


def clean_string(raw_s: str) -> tuple[str, str] | None:
    """返回 (speaker, text)；不是正文就返回 None。"""
    s = JUNK_CHARS.sub("", raw_s)
    s = s.replace("\\", "").strip()
    if not s:
        return None
    speaker = ""
    m = SPEAKER.match(s)
    if m:
        speaker = m.group("name").strip().strip('"')
        s = s[m.end():]
    s = s.strip().strip('"').strip()
    if not s:
        return None
    if ASSET.match(s):
        return None
    if s.startswith("Ｓｅｅｎ") or s.startswith("Seen"):
        return None
    # 正文判据：至少 2 个汉字/假名，且不是纯 ASCII
    if len(CJK.findall(s)) < 2:
        return None
    # 说话人名里混进命令符的丢掉
    if speaker and (len(speaker) > 12 or speaker[0] in "{}[]$@"):
        speaker = ""
    return speaker, s


def load_scene(path: Path) -> tuple[bytes, str, list[tuple[bool, str]]]:
    body = scene_bytecode(path)
    if body is None:
        return b"", "cp932", []
    parser = AllStrings(body)
    raws = parser.parse()
    codec = pick_codec(raws)
    flags = parser.in_select + [False] * (len(raws) - len(parser.in_select))
    return body, codec, [(flags[i], r.decode(codec, "replace")) for i, r in enumerate(raws)]


def main() -> None:
    files = sorted(G00.glob("*.TXT"))
    entries = []
    for f in files:
        m = SCENE_RE.match(f.name)
        if not m:
            continue
        body, codec, strs = load_scene(f)
        entries.append({"name": f.name, "num": int(m.group(1)), "body": body,
                        "codec": codec, "strs": strs})
    print(f"场景文件 {len(entries)} 个")

    # 字节码或正文完全相同的场景（同一场景被放进多个号段）只保留第一次出现
    seen: dict[str, str] = {}
    kept, dupes = [], []
    for e in entries:
        key = "\x00".join(s for _sel, s in e["strs"]) or e["body"].hex()
        if key and key in seen:
            dupes.append((e["name"], seen[key]))
            continue
        if key:
            seen[key] = e["name"]
        kept.append(e)
    print(f"去重：保留 {len(kept)}，丢弃重复 {len(dupes)} -> {[d[0] for d in dupes]}")

    records: list[dict] = []
    block = None
    codec_used: set[str] = set()
    n_speech = n_narr = n_choice = 0
    for e in kept:
        texts: list[tuple[bool, str, str]] = []
        for sel, s in e["strs"]:
            got = clean_string(s)
            if got:
                texts.append((sel, got[0], got[1]))
        chars = sum(len(t[2]) for t in texts)
        # 菜单/资源场景：正文太少，跳过（SEEN0500-0509 / 8500 / 9000 这类）
        if chars < 120:
            continue
        b = e["num"] // 1000
        if b != block:
            block = b
            records.append({"kind": "part", "speaker": "",
                            "text": f"第 {b} 段 · SEEN{b}000–{b}999"})
        date = next((t[2] for t in texts if DATE.match(t[2])), "")
        label = f"SEEN{e['num']:04d}" + (f" · {date}" if date else "")
        records.append({"kind": "section", "speaker": "", "text": label})
        codec_used.add(e["codec"])
        for sel, speaker, s in texts:
            if DATE.match(s):
                continue
            if sel and not speaker:
                records.append({"kind": "choice", "speaker": "", "text": s})
                n_choice += 1
            elif speaker:
                records.append({"kind": "speech", "speaker": speaker, "text": s})
                n_speech += 1
            else:
                records.append({"kind": "narration", "speaker": "", "text": s})
                n_narr += 1
        print(f"  {e['name']:<14} {e['codec']:<6} {len(texts):>4} 条 {chars:>6,} 字")

    print(f"speech={n_speech} narration={n_narr} choice={n_choice} codecs={codec_used}")
    write_book(
        root=ROOT,
        records=records,
        file="g00/SEEN####.TXT (142 scenes)",
        codec="cp932",
        engine="reallive-1.x",
        title="ONE ～輝く季節へ～",
        note=("剧本在 g00\\SEEN####.TXT（每文件一个场景块，头部 +0x20/+0x24/+0x28 = "
              "码偏移/解压长度/存储长度，NLS+XOR 解压）；根 Seen.txt 是空的 10000 项索引。"
              "原文日文（生肉），Seen8211/Seen8221 两个文件是 GBK 中文（汉化补丁残留）。"
              "select() 参数表里的裸串单列为 choice；场景号后两位是同一章节的分支变体，"
              "共通场景在各分支各存一份，未合并。"),
    )


if __name__ == "__main__":
    sys.exit(main())
