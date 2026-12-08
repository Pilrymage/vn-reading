#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""One-off repair: restore sprite_name() with pose-suffix stripping."""
from __future__ import annotations

import re
from pathlib import Path

P = Path(__file__).resolve().parent / "engine_nitroplus.py"

NEW = '''def sprite_name(raw: str) -> str:
    """`stリュウ通常` -> `リュウ`, `弓アップ` -> `弓`.

    Sprite identifiers append a pose/expression word; those are noise in a
    book, so a trailing pose token is removed when what remains is non-empty.
    """
    name = re.sub(r"^st", "", raw).strip()
    poses = (
        "通常|アップ|引き|寄り|半身|全身|バスト|立ち絵|"
        "笑い|怒り|悲しみ|無表情|照れ|驚き|残酷な笑い|"
        "刀抜き身下げ|刀抜き身突きつけ|刀無し|刀抜き身|"
        "戦闘|鞘込め|構え|鞭腕|裸|"
        "右肘切れ胴体|左目押さえ|両手胸|懐手|足閉じ"
    )
    trimmed = name
    for _ in range(3):
        nxt = re.sub(rf"(?:{poses})$", "", trimmed)
        if nxt == trimmed:
            break
        trimmed = nxt
    return trimmed.strip() or name


'''


def main() -> int:
    s = P.read_text(encoding="utf-8")
    start = s.find("def sprite_name(raw: str) -> str:")
    if start < 0:
        raise SystemExit("sprite_name not found")
    end = s.find("def ", start + 10)
    s = s[:start] + NEW + s[end:]
    P.write_text(s, encoding="utf-8")
    print("restored sprite_name")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
