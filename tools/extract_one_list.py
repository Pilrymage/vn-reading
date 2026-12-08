# -*- coding: utf-8 -*-
"""ONE（096）场景清单：每个 g00\\SEEN*.TXT 解压后看字符串规模与开头文本。

用途：判断 1xxx/2xxx 这类编号是不是同一场景的不同分支变体，从而决定 part 划分与去重。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_reallive as RL  # noqa: E402

G00 = Path(r"F:\Galgame\_extract\096-One To the Radiant Season"
           r"\[980626][Tactics] ONE ～輝く季節へ～ 通常版\g00")
CJK = re.compile("[\u3040-\u30ff\u4e00-\u9fff]")
# 引擎资源名：纯 ASCII，不含日文
ASSET = re.compile(r"^[A-Za-z0-9_.]{1,24}$")


class AllStrings(RL.ScenarioParser):
    """这一步只关心字符串，不做 msg 函数过滤（老引擎的 module/func 编号不同）。"""

    def _is_msg_fn(self) -> bool:
        return True

    def _in_call(self) -> bool:
        return True


def scene_strings(path: Path) -> tuple[bytes, list[str]]:
    got = RL._scenario_body(path.read_bytes())
    if got is None:
        return b"", []
    body = got[0]
    return body, list(AllStrings(body).parse())


def clean(raw: bytes) -> str:
    s = raw.decode("cp932", "replace")
    return s.strip().strip('"')


def prose(raw: bytes) -> str:
    s = clean(raw)
    if s.startswith("【"):
        s = s.split("】", 1)[-1]
    s = s.strip().strip('"')
    return s


def is_prose(raw: bytes) -> bool:
    s = prose(raw)
    if len(s) < 4:
        return False
    if ASSET.match(s):
        return False
    return len(CJK.findall(s)) >= 3


def main() -> None:
    files = sorted(G00.glob("*.TXT"))
    print(f"# {len(files)} scene files")
    grand = 0
    for f in files:
        body, strs = scene_strings(f)
        texts = [prose(r) for r in strs if is_prose(r)]
        chars = sum(len(t) for t in texts)
        grand += chars
        head = " / ".join(t[:28] for t in texts[:2])
        print(f"{f.name}  raw={f.stat().st_size:>6,} dc={len(body):>7,} "
              f"str={len(strs):>4} prose={len(texts):>4} chars={chars:>7,} | {head}")
    print(f"# total prose chars {grand:,}")


if __name__ == "__main__":
    sys.exit(main())
