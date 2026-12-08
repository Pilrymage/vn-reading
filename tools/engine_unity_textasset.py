#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Dump TextAssets from one or more Unity containers, detect encoding + language.

    python engine_unity_textasset.py <outdir> <file> [more...]
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

import UnityPy

KANA = re.compile(r"[\u3040-\u30ff]")
HAN = re.compile(r"[\u4e00-\u9fff]")
CJK = re.compile(r"[\u3000-\u303f\u4e00-\u9fff\u3040-\u30ff\uff00-\uffef]")


def score(text: str) -> dict:
    n = max(len(text), 1)
    han = len(HAN.findall(text))
    kana = len(KANA.findall(text))
    return {
        "chars": len(text),
        "han": han,
        "kana": kana,
        "kana_ratio_to_han": round(kana / max(han, 1), 3),
        "cjk_ratio": round(len(CJK.findall(text)) / n, 3),
    }


def decode_any(raw: bytes) -> tuple[str, str]:
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", "replace"), "utf-8-sig"
    for enc in ("utf-8", "utf-16-le", "gb18030", "cp932"):
        try:
            text = raw.decode(enc)
        except UnicodeDecodeError:
            continue
        # heuristic: too many replacement chars -> wrong codec
        if text.count("\ufffd") <= max(2, len(text) // 200):
            cjk = len(CJK.findall(text))
            if cjk or enc == "utf-8":
                return text, enc
    return raw.decode("utf-8", "replace"), "utf-8-replace"


def main() -> None:
    outdir = Path(sys.argv[1])
    outdir.mkdir(parents=True, exist_ok=True)
    index = []
    for p in sys.argv[2:]:
        path = Path(p)
        print(f"=== {path}")
        try:
            env = UnityPy.load(str(path))
        except Exception as exc:  # noqa: BLE001
            print(f"  !! {exc}")
            continue
        seen: Counter[str] = Counter()
        for obj in env.objects:
            if obj.type.name != "TextAsset":
                continue
            try:
                d = obj.read()
                name = getattr(d, "m_Name", "") or f"unnamed_{obj.path_id}"
                script = d.m_Script
                if isinstance(script, str):
                    script = script.encode("utf-8", "surrogateescape")
            except Exception as exc:  # noqa: BLE001
                print(f"  !! read {obj.path_id}: {exc}")
                continue
            text, codec = decode_any(script)
            seen[name] += 1
            fn = f"{name}.{seen[name]}{'.' + path.parent.name if False else ''}.{codec}.txt"
            fn = re.sub(r'[\\/:*?"<>|]', "_", fn)
            (outdir / fn).write_text(text, encoding="utf-8")
            st = score(text)
            index.append({"name": name, "container": str(path), "file": fn, "codec": codec, **st})
            print(f"  {st['chars']:>8} han={st['han']:>6} kana={st['kana']:>6} "
                  f"k/h={st['kana_ratio_to_han']:<6} {codec:<10} {name}")
    (outdir / "_index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(f"\n{len(index)} text assets -> {outdir}")


if __name__ == "__main__":
    main()
