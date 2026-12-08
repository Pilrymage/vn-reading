#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""091-Summer Pockets -- extract the Chinese script out of `dat/*.dbs`.

本作正文不在 `SceneZH.pck` 里：场景包只有逻辑、说话人名/SE 名，以及极少数
`___sp_text_<id>` 标记（363 个场景里只有 5 个带，共 10 条）。真正的正文在
`Summer Pockets/dat/*.dbs` 这个外部文本库里，每个主线章节一个文件，每条记录带
日/英/中三语，第 3 列就是简体中文。

容器格式见 `engine_sp_dbs.py` 的模块文档；本脚本只做「取中文 → 按章节组织 →
emit.write_book」。

场景级切分不可得（证据见 data/engine_trials/sp_text.json），所以 `part` 用章节。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import engine_sp_dbs as D  # noqa: E402
from emit import write_book  # noqa: E402

ROOT = "091-Summer Pockets"
INSTALL = Path(r"F:\Galgame\_extract\091-Summer Pockets\Summer Pockets")
DAT = INSTALL / "dat"

# (文件, 中文章节名) in reading order
CHAPTERS: list[tuple[str, str]] = [
    ("10_Prologue.dbs", "序章"),
    ("20_shiroha.dbs", "白羽线"),
    ("30_ao.dbs", "苍线"),
    ("40_kamome.dbs", "鸥线"),
    ("50_tsumugi.dbs", "䌷线"),
    ("60_umi.dbs", "海线"),
    ("70_Epilogue.dbs", "终章"),
    ("80_etc.dbs", "番外篇"),
]
APPENDIX: list[tuple[str, str]] = [
    ("91_shimamon_fight.dbs", "附录 A：岛民战斗"),
    ("90_table_tennis.dbs", "附录 B：乒乓球"),
    ("99_record.dbs", "附录 C：记录"),
    ("namae_all.dbs", "附录 D：人物名表"),
]

CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff]")
# 引擎残留 / 排版噪声
JUNK = re.compile(
    r"^\s*$"
    r"|^[\s\-=_*#~.?？!！…、。，,.·:：;；/\\|<>\[\]{}()（）「」『』\"'`]+$"
    r"|^%[sd]"
    r"|___sp_text_"
)
CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def clean(s: str) -> str:
    # 岛民战斗/乒乓球的消息模板：`@攻撃側の島モンの名前 "的" @文字青 "睡着了" @文字リセット "！"`
    # 去掉 `@命令` 与引号，留下可读的中文片段。
    if "@" in s:
        s = re.sub(r'@[^\s"]*', "", s)
        s = s.replace('"', "").replace("+", "")
    s = CTRL.sub("", s)
    s = s.replace("\r", " ").replace("\n", " ").replace("\u3000", " ")
    s = re.sub(r"\s{2,}", " ", s).strip()
    return s


def zh_lines(path: Path) -> tuple[list[str], dict]:
    data = D.decode(path)
    h = D.parse_header(data)
    codec = D.detect_codec(data, h)
    ncol = len(D.column_types(data, h))
    vals = D.values(data, h, codec)
    rows = [vals[i * ncol:(i + 1) * ncol] for i in range(len(vals) // ncol)]
    out: list[str] = []
    dropped = 0
    for r in rows:
        s = r[2] if len(r) > 2 else ""
        if not isinstance(s, str):
            dropped += 1
            continue
        s = clean(s)
        if JUNK.search(s) or not CJK.search(s):
            dropped += 1
            continue
        out.append(s)
    return out, {"file": path.name, "rows": len(rows), "kept": len(out),
                 "dropped": dropped, "codec": codec, "columns": ncol}


def main() -> None:
    records: list[dict] = []
    report: list[dict] = []
    for fname, title in CHAPTERS:
        p = DAT / fname
        if not p.exists():
            print(f"  MISSING {fname}")
            continue
        lines, info = zh_lines(p)
        info["part"] = title
        report.append(info)
        records.append({"kind": "part", "speaker": "", "text": title})
        records.extend({"kind": "narration", "speaker": "", "text": s} for s in lines)
        print(f"  {fname:24s} rows={info['rows']:>5d} kept={info['kept']:>5d} "
              f"chars={sum(len(s) for s in lines):>7d}  -> {title}")

    for fname, title in APPENDIX:
        p = DAT / fname
        if not p.exists():
            continue
        lines, info = zh_lines(p)
        info["part"] = title
        report.append(info)
        if not lines:
            continue
        records.append({"kind": "part", "speaker": "", "text": title})
        records.extend({"kind": "text", "speaker": "", "text": s} for s in lines)
        print(f"  {fname:24s} rows={info['rows']:>5d} kept={info['kept']:>5d} "
              f"chars={sum(len(s) for s in lines):>7d}  -> {title}")

    body = [r for r in records if r["kind"] == "part" or r["text"]]
    if len(body) < 200:
        raise SystemExit(f"only {len(body)} records -- refusing to write a stub")

    out = write_book(
        root=ROOT,
        records=records,
        file="Summer Pockets/dat/{10_Prologue,20_shiroha,30_ao,40_kamome,"
             "50_tsumugi,60_umi,70_Epilogue,80_etc}.dbs",
        codec="utf-16le",
        engine="siglus",
        note="正文取自 dat/*.dbs 外部文本库（SiglusEngine 数据库：LZSS + 双 16 字节 "
             "XOR 层），每条记录含日/英/中三语，取第 3 列简体中文。SceneZH.pck 只有逻辑"
             "与 ___sp_text_<id> 标记，无正文。场景级切分不可得，part 按章节。",
    )
    print("wrote", out)
    import json
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
