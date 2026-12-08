#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""022-Chaos;Child -- LM repair of the OCR charmap + book build.

`extract_sc3_cc3.py ocr` recovers the slot->char map from `font1_1.dds` with a
monotone DP, but template matching is ~85-90% per slot.  This pass fixes the
rest with the language model: every slot appears hundreds of times in the
216 scripts, so for each slot we score its top-40 shape matches by the
bigram log-likelihood they induce over the whole corpus and keep the best one
that still respects the atlas' strictly-increasing Unicode order.

    python engine_sc3_cc_build.py refine   # repair the map
    python engine_sc3_cc_build.py show      # print decoded samples
    python engine_sc3_cc_build.py write     # emit the book
"""
from __future__ import annotations

import bisect
import collections
import json
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import emit                                     # noqa: E402
from extract_sc3_cc3 import candidates as cand_chars   # noqa: E402
from engine_mpk import read_mpk                 # noqa: E402
from extract_sc3_cc import GAME, sc3_strings    # noqa: E402

ROOT = "022-Chaos;Child"
DATA = Path(__file__).resolve().parent.parent / "data"
RECORDS = DATA / "nitro_records"
CLEAN = RECORDS / f"{ROOT}-clean.json"

# characters that only ever come out of mis-parsed control blocks
JUNK = set("①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳")


def load_map() -> dict[int, str]:
    import importlib
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    return importlib.import_module("extract_sc3_cc_charmap").charmap()


def script_names() -> list[str]:
    raw = (GAME / "USRDIR" / "script.mpk").read_bytes()
    return [n for n, _o, _s in read_mpk(GAME / "USRDIR" / "script.mpk")]


def iter_bodies():
    """Yield (script name, string index, body bytes)."""
    raw = (GAME / "USRDIR" / "script.mpk").read_bytes()
    ent = {n: (o, s) for n, o, s in read_mpk(GAME / "USRDIR" / "script.mpk")}
    for name in sorted(ent):
        o, s = ent[name]
        for k, body in enumerate(sc3_strings(raw[o:o + s])):
            yield name, k, body


def tokens(body: bytes) -> list[object]:
    """Split a message body into literal chars (str) and glyph slots (int)."""
    out: list[object] = []
    i, n = 0, len(body)
    while i < n - 1:
        c = body[i]
        if c == 0x80:
            out.append(chr(body[i + 1]))
            i += 2
        elif c >= 0x81:
            out.append(((c << 8) | body[i + 1]) & 0x7FFF)
            i += 2
        else:
            i += 1
    return out


# -------------------------------------------------------------------- LM ---
def build_lm(exclude: str) -> tuple[dict[int, int], dict[int, int], int]:
    """Unigram + bigram counts over the library's Chinese books."""
    uni: collections.Counter = collections.Counter()
    bi: collections.Counter = collections.Counter()
    for f in sorted(RECORDS.glob("*.json")):
        if f.name.startswith(exclude) or "-tree" in f.name or f.name == CLEAN.name:
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        for r in d.get("records", []):
            t = r.get("text") or ""
            prev = 0
            for ch in t:
                c = ord(ch)
                if c < 0x20:
                    continue
                uni[c] += 1
                if prev:
                    bi[(prev << 16) | c] += 1
                prev = c
    return dict(uni), dict(bi), sum(uni.values())


def refine() -> int:
    cmap = load_map()
    cands = {int(k): v for k, v in json.loads(CANDS.read_text(encoding="utf-8")).items()}
    uni, bi, tot = build_lm(ROOT)
    print(f"LM: {len(uni)} unigrams, {len(bi)} bigrams, {tot} chars")

    # token streams and per-slot occurrence lists
    streams: list[list[object]] = []
    occ: dict[int, list[tuple[int, int]]] = collections.defaultdict(list)
    for _name, _k, body in iter_bodies():
        tk = tokens(body)
        idx = len(streams)
        streams.append(tk)
        for pos, t in enumerate(tk):
            if isinstance(t, int):
                occ[t].append((idx, pos))
    print(f"{len(streams)} strings, {len(occ)} slots in use")

    FLOOR = -12.0

    def lp(a: int, b: int) -> float:
        """log P(b|a) with add-0.5 smoothing."""
        if a == 0 or b == 0:
            return 0.0
        ua = uni.get(a, 0)
        p = (bi.get((a << 16) | b, 0) + 0.35) / (ua + 0.35 * len(uni))
        return math.log(p) if p > 0 else FLOOR

    def score_slot(slot: int, ch: str) -> float:
        c = ord(ch)
        s = 0.0
        for si, pos in occ[slot]:
            tk = streams[si]
            a = tk[pos - 1] if pos else ""
            b = tk[pos + 1] if pos + 1 < len(tk) else ""
            pa = ord(a) if isinstance(a, str) and a else 0
            pb = ord(b) if isinstance(b, str) and b else 0
            s += lp(pa, c) + lp(c, pb)
        return s

    order = sorted(occ)
    pos_of = {s: i for i, s in enumerate(order)}
    pool = [ch for ch in cand_chars()
            if 0x20 <= ord(ch) and not (0x2460 <= ord(ch) <= 0x27FF)]
    pool.sort(key=ord)
    poolcp = [ord(c) for c in pool]
    print(f"candidate pool {len(pool)}")

    changed = 0
    for _pass in range(3):
        ch2 = 0
        for slot in order:
            cur = cmap.get(slot)
            if not cur:
                continue
            i = pos_of[slot]
            lo = ord(cmap.get(order[i - 1], "\x20")) if i else 0x20
            hi = ord(cmap.get(order[i + 1], "\uffff")) if i + 1 < len(order) else 0xFFFD
            # candidates inside the Unicode window the monotone order allows,
            # plus the shape matches the OCR was most confident about
            a = bisect.bisect_right(poolcp, lo)
            b = bisect.bisect_left(poolcp, hi)
            trial = set(cands.get(slot, [])[:6])
            trial.add(cur)
            best_ch, best_sc = cur, score_slot(slot, cur)
            for cand in trial:
                c = ord(cand)
                if not (lo < c < hi):
                    continue
                sc = score_slot(slot, cand)
                if sc > best_sc + 1e-6:
                    best_ch, best_sc = cand, sc
            if best_ch != cur:
                cmap[slot] = best_ch
                ch2 += 1
        changed += ch2
        print(f"  pass: {ch2} slots changed")
        if not ch2:
            break
    vals = [ord(cmap[s]) for s in order if s in cmap]
    bad = sum(1 for a, b in zip(vals, vals[1:]) if b <= a)
    print(f"repaired {changed} slots, monotone violations {bad}")
    CHARMAP.write_text(json.dumps({str(k): v for k, v in sorted(cmap.items())},
                                  ensure_ascii=False, indent=0), encoding="utf-8")
    for s in (0x1A1, 0x1B6, 0x1BC, 0x1BD, 0x26A, 0x2A1, 0x75A, 0x87C, 0x8C5,
              0xB0C, 0xEBD, 0x1392):
        print(f"   slot {s:#06x} = {cmap.get(s)!r}")
    return 0


# ---------------------------------------------------------------- decode ---
def decode_tokens(tk: list[object], cmap: dict[int, str]) -> str:
    out = []
    for t in tk:
        if isinstance(t, str):
            out.append(t)
        else:
            out.append(cmap.get(t, ""))
    s = "".join(out)
    return "".join(ch for ch in s if ch not in JUNK)


def split_name_text(body: bytes) -> tuple[bytes, bytes]:
    """`01 <name> 02 <text> 03` -> (name, text); otherwise ('', body)."""
    if body[:1] == b"\x01":
        e = body.find(b"\x02", 1)
        if e > 0:
            return body[1:e], body[e + 1:]
    return b"", body


PREFIX = {
    "01": "第一章", "02": "第二章", "03": "第三章", "04": "第四章",
    "05": "第五章", "06": "第六章", "07": "第七章", "08": "第八章",
    "09": "第九章", "10": "第十章", "11": "第十一章",
    "ah": "有村线", "kh": "香月线", "kn": "结衣线", "tr": "true 线",
    "uk": "来栖线",
}
SYSTEM = {"_startup_win", "_system", "_tips", "main00", "main90", "macrosys",
          "macrosys2", "mstart", "zz", "zzz", "clrflg", "anime", "_map"}


def cmd_show() -> int:
    cmap = load_map()
    want = ("cc_01_01.scx", "cc_02_02.scx", "_system.scx")
    shown = 0
    for name, _k, body in iter_bodies():
        if name not in want:
            continue
        _nm, text = split_name_text(body)
        t = decode_tokens(tokens(text), cmap)
        if len(t) >= 8:
            print(f"  [{name}] {t[:64]}")
            shown += 1
        if shown > 24:
            break
    return 0


def cmd_write() -> int:
    cmap = load_map()
    records: list[dict] = []
    group_prev = ""
    by_file: dict[str, list[tuple[str, str]]] = collections.defaultdict(list)
    for name, _k, body in iter_bodies():
        nm_b, tx_b = split_name_text(body)
        speaker = decode_tokens(tokens(nm_b), cmap).strip() if nm_b else ""
        text = decode_tokens(tokens(tx_b), cmap).strip()
        if len(text) < 1:
            continue
        by_file[name].append((speaker, text))

    def key(name: str):
        m = re.match(r"cc_([a-z0-9]{2})_(\d+)", name)
        if m:
            return (0, m.group(1), int(m.group(2)))
        return (1, name, 0)

    for name in sorted(by_file, key=key):
        stem = name[:-4] if name.endswith(".scx") else name
        grp = stem.split("_")[1] if "_" in stem else stem
        label = PREFIX.get(grp, "系统文本" if stem in SYSTEM or grp in SYSTEM else grp)
        if grp != group_prev:
            records.append({"kind": "part", "text": label})
            group_prev = grp
        records.append({"kind": "section", "text": stem})
        for spk, text in by_file[name]:
            if spk:
                records.append({"kind": "speech", "speaker": spk, "text": text})
            else:
                records.append({"kind": "narration", "text": text})
    print(f"{len(records)} records before normalise")
    out = emit.write_book(
        root=ROOT, records=records, file="USRDIR/script.mpk",
        codec="SC3 glyph slot -> font1_1.dds atlas (OCR) -> Unicode",
        engine="MAGES/5pb SC3 (MPK v2 + .scx message banks + DXT5 glyph atlas)",
        note="码表不在 exe 里：汉化把中文字形写进了 system.mpk 的 font1_1.dds，"
             "槽位就是码位，字形按 Unicode 排序；本表由图集 OCR + 语言模型修复得到",
    )
    print(f"-> {out}")
    return 0


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "show"
    if cmd == "refine":
        return refine()
    if cmd == "show":
        return cmd_show()
    if cmd == "write":
        return cmd_write()
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
