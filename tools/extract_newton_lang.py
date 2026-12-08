#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Parse CatSystem2's external localisation file `language_cn.txt`.

Format (observed on 103-Newton):

    // comment
    $AAAA-BBBB$          <- 8 hex digits: table/message id, ASCII, $-wrapped
    <text>               <- one or more lines, until the next `$id$` or blank line
    <blank>

Sentinels inside the text: `$empty$` (make the string empty), `$nr$` (do not
convert).  UTF-8 with BOM.
"""
from __future__ import annotations

import collections
import re
import sys
from pathlib import Path

LANG = Path(
    r"F:\Galgame\_extract\103-Newton And the Apple Tree"
    r"\Newton and the Apple Tree\language_cn.txt"
)

ID_RE = re.compile(r"^\$([0-9A-Fa-f]{4})-([0-9A-Fa-f]{4})\$$")
CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
KANA = re.compile(r"[\u3040-\u30ff]")


def parse(path: Path = LANG) -> list[dict]:
    text = path.read_text(encoding="utf-8-sig")
    out: list[dict] = []
    cur: dict | None = None
    for raw in text.splitlines():
        line = raw.rstrip()
        m = ID_RE.match(line.strip())
        if m:
            cur = {"a": m.group(1), "b": m.group(2), "lines": []}
            out.append(cur)
            continue
        if cur is None:
            continue          # preamble comments
        if not line.strip():
            if cur["lines"]:
                cur = None    # blank line terminates the block
            continue
        if line.lstrip().startswith("//") and not cur["lines"]:
            cur["comment"] = line.strip()
            continue
        cur["lines"].append(line)
    for e in out:
        e["text"] = "\n".join(e["lines"]).strip()
        e["key"] = f"{e['a']}-{e['b']}"
        e.pop("lines", None)
    return out


def main() -> None:
    ents = parse()
    print(f"entries={len(ents)}")
    groups = collections.Counter(e["a"] for e in ents)
    print("groups:", {k: v for k, v in sorted(groups.items())})
    n_cjk = sum(1 for e in ents if CJK.search(e["text"]))
    n_kana = sum(1 for e in ents if KANA.search(e["text"]))
    chars = sum(len(e["text"]) for e in ents)
    print(f"with CJK={n_cjk}  with kana={n_kana}  chars={chars}")
    sent = collections.Counter()
    for e in ents:
        if e["text"] in ("$empty$", "$nr$"):
            sent[e["text"]] += 1
    print("sentinels:", dict(sent))
    multi = [e for e in ents if "\n" in e["text"]]
    print(f"multi-line={len(multi)}", [e["key"] for e in multi[:6]])

    for g in ("0000", "0001", "0010", "0100", "0500", "0520", "1000", "1010", "1020"):
        print(f"\n##### group {g}")
        for e in [x for x in ents if x["a"] == g][:8]:
            print(f"  {e['key']}  {e['text'][:70]!r}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
