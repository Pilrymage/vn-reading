#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""057 Dies irae: probe the Malie EXEC structure (seg3/seg4/seg6 + ident/function/label tables).

Read-only.  Prints the tables the flat extractor ignored, so the route/graph
analysis has real evidence to work from.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import engine_light_malie as M  # noqa: E402

EXE = Path(r"F:\Galgame\_extract\057-Dies Irae\Dies irae ～Acta est Fabula～\malie_chs.exe")
EXE_JP = Path(r"F:\Galgame\_extract\057-Dies Irae\Dies irae ～Acta est Fabula～\malie.exe")


def strlen(raw: bytes) -> str:
    return raw.decode("utf-16le", "replace").rstrip("\x00")


class Tables:
    """Re-parse the six segments and keep the tables ExecImage discards."""

    def __init__(self, data: bytes):
        self.data = data
        self.version = 0
        first4 = struct.unpack_from("<I", data, 0)[0] if len(data) >= 4 else 0
        if first4 > 5000 or first4 == 0:
            at2 = struct.unpack_from("<I", data, 2)[0] if len(data) >= 6 else 0
            if (at2 & M.STRING_FLAG) and (at2 & ~M.STRING_FLAG) < 10000:
                self.version = 1
        r = M.Reader(data)
        self.idents: list[tuple[str, int]] = []
        self.functions: list[tuple[str, tuple[int, int, int]]] = []
        self.labels: list[tuple[str, int]] = []
        if self.version == 1:
            r.u16()
            while r.off + 4 <= len(data):
                peek = struct.unpack_from("<I", data, r.off)[0]
                if not (peek & M.STRING_FLAG):
                    break
                nm = strlen(r.string())
                r.vartype()
                args = [r.u32() for _ in range(4)]
                self.idents.append((nm, tuple(args)))
            r.u32()
        else:
            cnt = r.u32()
            for _ in range(cnt):
                nm = strlen(r.string())
                r.vartype()
                args = [r.u32() for _ in range(4)]
                self.idents.append((nm, tuple(args)))
            r.u32()
        fn = r.u32()
        for _ in range(fn):
            nm = strlen(r.string())
            self.functions.append((nm, tuple(r.u32() for _ in range(3))))
        ln = r.u32()
        for _ in range(ln):
            nm = strlen(r.string())
            self.labels.append((nm, r.u32()))
        self.seg3 = r.block()
        self.code = r.block()
        if self.version == 1:
            n = r.u32()
            self._pairs = [(r.u32(), r.u32()) for _ in range(n)]
            self.seg5 = r.block()
            self._offsets = None
        else:
            pivot = r.off
            val = struct.unpack_from("<I", data, pivot)[0]
            is_v2 = False
            if 0 < val < 200000:
                after = pivot + 4 + val * 8
                if after + 4 <= len(data):
                    cand = struct.unpack_from("<I", data, after)[0]
                    if after + 4 + cand == len(data):
                        is_v2 = True
            if is_v2:
                self.version = 2
                n = r.u32()
                self._pairs = [(r.u32(), r.u32()) for _ in range(n)]
                self.seg5 = r.block()
                self._offsets = None
            else:
                self.seg5 = r.block()
                n = r.u32()
                self._offsets = list(struct.unpack_from("<%dI" % n, data, r.off))
                r.off += 4 * n
                self._pairs = None
        self.end = r.off


def main() -> int:
    path = EXE_JP if "--jp" in sys.argv else EXE
    raw, layer = M.load_exec(str(path))
    t = Tables(raw)
    img = M.ExecImage(raw)
    print(f"file={path.name} layer={layer} exec={len(raw)}B version={t.version} parsed_end={t.end} ok={img.ok()}")
    print(f"idents={len(t.idents)} functions={len(t.functions)} labels={len(t.labels)} "
          f"seg3={len(t.seg3)}B code={len(t.code)}B seg5={len(t.seg5)}B messages={img.message_count()}")
    print("\n-- idents (first 60) --")
    for nm, args in t.idents[:60]:
        print(f"  {nm!r:40} {args}")
    print("\n-- idents whose name looks like a scene/chapter --")
    import re
    for nm, args in t.idents:
        if re.search(r"(scen|chr|chap|route|Kasumi|Kei|Marie|Rea|ル|序|終|章)", nm, re.I):
            print(f"  {nm!r:40} {args}")
    print("\n-- functions (first 80) --")
    for nm, args in t.functions[:80]:
        print(f"  {nm!r:44} {args}")
    print(f"\n-- function name histogram (prefix) --")
    from collections import Counter
    c = Counter(re.sub(r"\d+", "#", nm) for nm, _ in t.functions)
    for k, n in c.most_common(40):
        print(f"  {k!r:44} {n}")
    print("\n-- labels (first 60) --")
    for nm, off in t.labels[:60]:
        print(f"  {nm!r:44} {off}")
    print("\n-- labels matching scene-ish names --")
    for nm, off in t.labels:
        if re.search(r"(scen|chr|chap|route|seq|序|終|章|共通)", nm, re.I):
            print(f"  {nm!r:44} {off}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
