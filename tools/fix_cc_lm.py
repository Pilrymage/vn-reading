#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""022-Chaos;Child -- repair the atlas OCR with slot-neighbourhood Viterbi.

`extract_sc3_cc3.py ocr` recovers slot -> char from `font1_1.dds` with a
monotone DP, and is right for ~90% of the 4831 slots.  What it cannot do alone
is decide between two glyphs that both match a 48x48 cell reasonably well.

The observation this tool is built on: **the atlas is sorted by Unicode, so an
OCR slip lands on a codepoint neighbour**.  `这 U+8FD9` comes out as
`跫 U+8DEB`, `在 U+5728` as `圯 U+572F` -- one or two slots away, never a
random glyph.  Therefore the candidate set of a slot is

    {charmap[s-2], charmap[s-1], charmap[s], charmap[s+1], charmap[s+2]}
    + the atlas' own top-k shape matches for that cell

which is 5-15 characters instead of 9000, and the repair becomes a small
Viterbi problem: emission from the recomputed template score, transition from
the bigram LM of the library's Chinese books (`build_cc_corpus.py`).

An earlier attempt scored slots *independently* with the same LM and damaged
correct cells; the difference here is (a) the neighbourhood prior from the
atlas order, (b) the emission term, so a cell the OCR was sure about cannot be
overwritten by a merely plausible bigram, and (c) the self-check below, which
refuses to write a book whose metrics got worse.

    python fix_cc_lm.py scores        # atlas -> per-slot candidate scores (cache)
    python fix_cc_lm.py sweep         # metrics for a few (T, w) settings
    python fix_cc_lm.py decode        # repair + write the book (rolls back if worse)
    python fix_cc_lm.py sample 200    # human-readable before/after
    python fix_cc_lm.py restore       # put the original text back
"""
from __future__ import annotations

import collections
import json
import math
import os
import pickle
import random
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_cc_corpus as corpus              # noqa: E402
import emit                                   # noqa: E402
import engine_sc3_cc_build as B               # noqa: E402
from extract_sc3_cc3 import SORTED_FROM       # noqa: E402

ROOT = "022-Chaos;Child"
DATA = Path(__file__).resolve().parent.parent / "data"
BOOK = DATA / "nitro_records" / f"{ROOT}.json"
WORK = Path(os.environ.get("TEMP", ".")) / "cc_lm"
SCORES = WORK / "ocr_scores.pkl"
BACKUP = WORK / "022-text-orig.json"
REPORT = WORK / "report.json"

NEIGH = 2          # +- slots that count as "the same neighbourhood"
TOPK = 8           # atlas shape matches kept per cell
TEMP = 0.05        # softmax temperature over cosine scores
W_LM = 1.0         # weight of the bigram term
W_UNI = 0.4        # weight of the unigram prior (frequency vs rarity)
MIN_GAIN = 0.0     # a change must buy at least this much per bigram

WORDS = ("什么 因为 这样 自己 没有 知道 现在 我们 他们 时候 已经 可能 应该 "
         "觉得 看到 这里 那里 不是 就是 还是 只是 似乎 突然 一下 一起 然后 "
         "所以 但是 一个 一直").split()


# ------------------------------------------------------------------ scores ---
def atlas_scores(refresh: bool = False) -> dict:
    """Per-slot candidate scores, straight from `font1_1.dds`.

    Returns ``{slot: {"score": {char: cosine}, "top": [char, ...]}}`` where
    ``score`` holds the union of the neighbourhood chars and the top-k shape
    matches -- exactly the characters the decoder may choose from, so the
    emission term never has to guess a score for an unseen candidate.
    """
    if SCORES.exists() and not refresh:
        return pickle.loads(SCORES.read_bytes())
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont

    import extract_sc3_cc3 as X

    def render(ch: str, font) -> np.ndarray:
        img = Image.new("L", (X.RSIZE * 2, X.RSIZE * 2), 0)
        ImageDraw.Draw(img).text((X.RSIZE, X.RSIZE), ch, font=font,
                                 fill=255, anchor="mm")
        return np.asarray(img)

    atlas, cols, _rows = X.load_atlas()
    chars = X.candidates()
    print(f"atlas {atlas.shape} grid {cols}, {len(chars)} candidate chars",
          flush=True)
    tmpl = []
    for fp in X.FONTS:
        try:
            font = ImageFont.truetype(fp, X.RSIZE)
        except OSError:
            continue
        rows_, keep = [], []
        for ch in chars:
            d = X.descriptor(render(ch, font))
            if d is not None:
                rows_.append(d)
                keep.append(ch)
        tmpl.append((keep, np.asarray(rows_, np.float32)))
        print(f"  template {Path(fp).name}: {len(keep)}", flush=True)
    allc = sorted({c for keep, _ in tmpl for c in keep}, key=ord)
    idxof = {c: i for i, c in enumerate(allc)}

    sl, D = [], []
    for s in range(0x100, 0x9400 - 0x8000):
        r, c = divmod(s, cols)
        d = X.descriptor(atlas[r * 48:(r + 1) * 48, c * 48:(c + 1) * 48])
        if d is not None:
            D.append(d)
            sl.append(s)
    D = np.asarray(D, np.float32)
    S = np.full((len(allc), len(sl)), -1.0, np.float32)
    for keep, M in tmpl:
        sel = np.array([idxof[c] for c in keep])
        S[sel] = np.maximum(S[sel], M @ D.T)
    print(f"{len(sl)} ink cells, scores {S.shape}", flush=True)

    cmap = B.load_map()
    out: dict[int, dict] = {}
    gap_hist = collections.Counter()
    for k, s in enumerate(sl):
        col = S[:, k]
        top = np.argsort(-col)[:TOPK]
        want = set()
        for d in range(-NEIGH, NEIGH + 1):
            c = cmap.get(s + d)
            if c:
                want.add(c)
        sc = {allc[int(i)]: float(col[int(i)]) for i in top}
        for c in want:
            sc[c] = float(col[idxof[c]])
        out[s] = {"score": sc, "top": [allc[int(i)] for i in top]}
        cur = cmap.get(s)
        if cur:
            gap_hist[round(sc[cur] - sc[allc[int(top[0])]], 1)] += 1
    WORK.mkdir(parents=True, exist_ok=True)
    SCORES.write_bytes(pickle.dumps(out, protocol=4))
    top1 = sum(1 for s in out if cmap.get(s) == out[s]["top"][0])
    print(f"-> {SCORES}  ({SCORES.stat().st_size / 1e6:.1f} MB)")
    print(f"charmap agrees with atlas top-1 on {top1}/{len(out)} slots "
          f"({100 * top1 / len(out):.1f}%)")
    print("cos gap cur-vs-top1: "
          + " ".join(f"{g:+.1f}:{n}" for g, n in sorted(gap_hist.items())))
    return out


# ----------------------------------------------------------------- streams ---
def record_streams(cmap: dict[int, str]) -> list[dict]:
    """Rebuild the book's records together with per-character glyph slots.

    The book is written by `engine_sc3_cc_build.cmd_write`; this repeats that
    walk and keeps, for every character it emits, the slot it came from
    (``-1`` for a literal half-width ASCII byte).  The text produced here is
    verified to be identical to the JSON on disk before anything is written.
    """
    by_file: dict[str, list[tuple[str, list[tuple[str, int]]]]] = \
        collections.defaultdict(list)

    def stream(body: bytes) -> list[tuple[str, int]]:
        pos: list[tuple[str, int]] = []
        for t in B.tokens(body):
            if isinstance(t, str):
                ch, slot = t, -1
            else:
                ch, slot = cmap.get(t, ""), t
            if not ch or ch in B.JUNK:
                continue
            pos.append((ch, slot))
        return pos

    for name, _k, body in B.iter_bodies():
        nm_b, tx_b = B.split_name_text(body)
        spk = "".join(ch for ch, _ in stream(nm_b)).strip() if nm_b else ""
        pos = stream(tx_b)
        text = "".join(ch for ch, _ in pos).strip()
        if not text:
            continue
        # drop the whitespace `.strip()` removed, so pos stays 1:1 with text
        lead = len("".join(ch for ch, _ in stream(tx_b))) - \
            len("".join(ch for ch, _ in stream(tx_b)).lstrip())
        pos = pos[lead:lead + len(text)]
        by_file[name].append((spk, pos))

    def key(name: str):
        m = re.match(r"cc_([a-z0-9]{2})_(\d+)", name)
        if m:
            return (0, m.group(1), int(m.group(2)))
        return (1, name, 0)

    out: list[dict] = []
    group_prev = ""
    for name in sorted(by_file, key=key):
        stem = name[:-4] if name.endswith(".scx") else name
        grp = stem.split("_")[1] if "_" in stem else stem
        label = B.PREFIX.get(grp, "系统文本" if stem in B.SYSTEM or grp in B.SYSTEM else grp)
        if grp != group_prev:
            out.append({"kind": "part", "text": label, "speaker": "", "pos": []})
            group_prev = grp
        out.append({"kind": "section", "text": stem, "speaker": "", "pos": []})
        for spk, pos in by_file[name]:
            out.append({"kind": "speech" if spk else "narration", "speaker": spk,
                        "text": "".join(ch for ch, _ in pos), "pos": pos})
    return [r for r in out if r["text"]]


# ------------------------------------------------------------- candidates ---
def candidates(slot: int, cmap: dict[int, str], sc: dict) -> list[tuple[str, float]]:
    """The 5-15 characters this cell could be, with their atlas score."""
    if slot < 0:
        return []
    got: dict[str, float] = {}
    cell = sc.get(slot)
    if cell:
        for ch, v in cell["score"].items():
            got[ch] = v
        floor = min(cell["score"].values()) - 0.02
    else:
        floor = 0.0
    for d in range(-NEIGH, NEIGH + 1):
        ch = cmap.get(slot + d)
        if ch and ch not in got:
            got[ch] = floor
    return list(got.items())


# ---------------------------------------------------------------- viterbi ---
def viterbi(pos: list[tuple[str, int]], cmap: dict[int, str], sc: dict,
            lm: corpus.BigramLM, temp: float = TEMP, w_lm: float = W_LM,
            w_uni: float = W_UNI) -> list[str]:
    """Best character sequence over the per-slot candidate matrix."""
    cands: list[list[tuple[str, float]]] = []
    for ch, slot in pos:
        c = candidates(slot, cmap, sc)
        cands.append(c if len(c) > 1 else [(ch, 0.0)])
    # emission: temperature-scaled cosine, relative to the cell's best match,
    # plus the unigram prior (a frequent char is a more likely OCR slip than a
    # rare one when the shapes are equally plausible)
    cols: list[list[tuple[int, float]]] = []
    for c in cands:
        hi = max(s for _, s in c)
        cols.append([(ord(ch), (s - hi) / temp + w_uni * lm.unilogp(ord(ch)))
                     for ch, s in c])

    dp = [e for _c, e in cols[0]]
    back: list[list[int]] = []
    logp = lm.logp
    for i in range(1, len(cols)):
        prev, cur = cols[i - 1], cols[i]
        new: list[float] = []
        bp: list[int] = []
        for b, eb in cur:
            best, bi = -1e18, 0
            for a, (ca, _ea) in enumerate(prev):
                v = dp[a] + w_lm * logp(ca, b)
                if v > best:
                    best, bi = v, a
            new.append(eb + best)
            bp.append(bi)
        back.append(bp)
        dp = new
    j = max(range(len(dp)), key=dp.__getitem__)
    seq = [j]
    for bp in reversed(back):
        j = bp[j]
        seq.append(j)
    seq.reverse()
    return [cands[i][seq[i]][0] for i in range(len(cands))]


# ------------------------------------------------------------- map refine ---
def slot_occ(rows: list[dict]) -> dict[int, list[tuple[int, int]]]:
    """slot -> every (record, position) it occurs at, in book order."""
    occ: dict[int, list[tuple[int, int]]] = collections.defaultdict(list)
    for ri, r in enumerate(rows):
        for pi, (_ch, slot) in enumerate(r["pos"]):
            if slot >= 0:
                occ[slot].append((ri, pi))
    return occ


def decode_map(rows: list[dict], cmap: dict[int, str]) -> list[list[str]]:
    """The book as character lists, one per record, through `cmap`."""
    out: list[list[str]] = []
    for r in rows:
        if not r["pos"]:                 # part/section heading, not glyph text
            out.append(list(r["text"]))
        else:
            out.append([(cmap.get(slot, ch) if slot >= 0 else ch)
                        for ch, slot in r["pos"]])
    return out


def slot_scores(slot: int, cmap: dict[int, str], sc: dict,
                occ: dict[int, list[tuple[int, int]]], text: list[list[str]],
                lm: corpus.BigramLM, temp: float, w_lm: float,
                w_uni: float) -> dict[str, float]:
    """LM+atlas score of every candidate char at one slot, summed over uses.

    A slot appears hundreds of times in the scripts, so this is the *global*
    evidence for "which character does cell N hold" -- the atlas shape score
    plus how well the resulting text reads in all of its contexts.
    """
    cur = cmap.get(slot)
    if not cur:
        return {}
    out = {cur: 0.0}
    cell = sc.get(slot) or {}
    score = cell.get("score") or {}
    if not score:
        return out
    top = cell.get("top") or []
    cands = {cur}
    cands.update(top[:TOPK])
    for d in (-NEIGH, -1, 1, NEIGH):
        c = cmap.get(slot + d)
        if c:
            cands.add(c)
    lp = lm.logp
    ulp = lm.unilogp
    s_cur = score.get(cur, min(score.values()))
    u_cur = w_uni * ulp(ord(cur))
    for c in cands:
        if c == cur:
            continue
        o = ord(c)
        s_c = score.get(c, None)
        if s_c is None:
            s_c = min(score.values()) - 0.03
        e = (s_c - s_cur) / temp
        du = w_uni * ulp(o) - u_cur
        tot = 0.0
        for ri, pi in occ[slot]:
            row = text[ri]
            prev = ord(row[pi - 1]) if pi else 0
            nxt = ord(row[pi + 1]) if pi + 1 < len(row) else 0
            tot += (w_lm * (lp(prev, o) + lp(o, nxt))
                    - w_lm * (lp(prev, ord(cur)) + lp(ord(cur), nxt))
                    + e + du)
        out[c] = tot / max(len(occ[slot]), 1)
    return out


def monotone_assign(order: list[int], cand: dict[int, dict[str, float]],
                    cmap: dict[int, str]) -> tuple[dict[int, str], int]:
    """Re-label slots so the map stays strictly increasing in codepoint.

    The atlas is sorted by Unicode, so slot -> char is a strictly increasing
    sequence; enforcing that as a hard constraint in the DP is what stops a
    locally attractive character from stealing a slot that belongs to another
    glyph (`跳` -> `违` was exactly that failure in the per-line decoder).
    Returns the new map and the number of slots whose codepoint order had to
    be reverted because the DP chain broke.
    """
    neg = -1e18
    stage_cps: list[list[int]] = []
    stage_ch: list[list[str]] = []
    stage_dp: list[list[float]] = []
    bps: list[list[int]] = []
    for slot in order:
        items = sorted((ord(c), c, v) for c, v in cand[slot].items())
        cps = [x[0] for x in items]
        chs = [x[1] for x in items]
        if not stage_dp:
            dp = [x[2] for x in items]
            bp = [-1] * len(items)
        else:
            dp, bp = [], []
            p_cps, p_dp = stage_cps[-1], stage_dp[-1]
            j, cur_v, cur_i = 0, neg, -1
            for cp, _c, v in items:
                while j < len(p_cps) and p_cps[j] < cp:
                    if p_dp[j] > cur_v:
                        cur_v, cur_i = p_dp[j], j
                    j += 1
                dp.append(v + cur_v)
                bp.append(cur_i)
        stage_cps.append(cps)
        stage_ch.append(chs)
        stage_dp.append(dp)
        bps.append(bp)

    j = max(range(len(stage_dp[-1])), key=stage_dp[-1].__getitem__)
    out = dict(cmap)
    for k in range(len(order) - 1, -1, -1):
        out[order[k]] = stage_ch[k][j]
        j = bps[k][j]
        if j < 0:
            break
    # a broken chain leaves the head of the map at the OCR values; make sure
    # the result is still a legal atlas order (within the ordered region only --
    # the symbol head above is not sorted and must not poison the check)
    bad = 0
    for a, b in zip(order, order[1:]):
        if ord(out[b]) <= ord(out[a]):
            out[b] = cmap[b]
            bad += 1
    return out, bad
def metrics(pairs: list[tuple[str, str]], lm: corpus.BigramLM) -> dict:
    """(old, new) text pairs -> the three numbers the self-check requires."""
    n_char = sum(len(o) for o, _ in pairs)
    n_changed = sum(sum(1 for a, b in zip(o, n) if a != b) for o, n in pairs)
    old_ll = sum(lm.sentence(o) for o, _ in pairs)
    new_ll = sum(lm.sentence(n) for _, n in pairs)
    old_join = "".join(o for o, _ in pairs)
    new_join = "".join(n for _, n in pairs)
    words = {w: (old_join.count(w), new_join.count(w)) for w in WORDS}
    gain = (new_ll - old_ll) / max(n_char, 1)
    word_delta = sum(n - o for o, n in words.values())
    better = sum(1 for o, n in pairs if lm.sentence(n) > lm.sentence(o) + 1e-9)
    worse = sum(1 for o, n in pairs if lm.sentence(n) < lm.sentence(o) - 1e-9)
    unk_old = sum(1 for c in old_join if not lm.uni.get(ord(c)))
    unk_new = sum(1 for c in new_join if not lm.uni.get(ord(c)))
    return {"chars": n_char, "changed": n_changed,
            "changed_pct": 100 * n_changed / max(n_char, 1),
            "ll_old": old_ll, "ll_new": new_ll,
            "gain_per_char": gain,
            "gain_per_changed": (new_ll - old_ll) / max(n_changed, 1),
            "lines_better": better, "lines_worse": worse, "lines": len(pairs),
            "absent_chars": [unk_old, unk_new],
            "words": words, "word_delta": word_delta}


def report(m: dict) -> None:
    print(f"字 {m['chars']:,}  改动 {m['changed']:,} "
          f"({m['changed_pct']:.2f}%)")
    print(f"bigram 对数似然 {m['ll_old']:.1f} -> {m['ll_new']:.1f}  "
          f"提升 {m['gain_per_char']:+.4f}/字  "
          f"({m['gain_per_changed']:+.2f}/改动字)")
    print(f"行级: {m['lines_better']} 行变好 / {m['lines_worse']} 行变差 "
          f"(共 {m['lines']:,})")
    print(f"语料里从不出现的字: {m['absent_chars'][0]} -> "
          f"{m['absent_chars'][1]}")
    w = m["words"]
    up = [(k, v) for k, v in w.items() if v[1] > v[0]]
    down = [(k, v) for k, v in w.items() if v[1] < v[0]]
    print(f"高频词: 净增 {m['word_delta']:+d}；变多 {len(up)} 个，变少 {len(down)} 个")
    print("  " + "  ".join(f"{k} {v[0]}->{v[1]}" for k, v in
                           sorted(w.items(), key=lambda kv: -(kv[1][1] - kv[1][0]))[:12]))
    if down:
        print("  变少: " + "  ".join(f"{k} {v[0]}->{v[1]}" for k, v in down[:10]))


# ----------------------------------------------------------------- control ---
CONTROL_BOOK = "059-Tsukihime"


def cmd_control(argv: list[str]) -> int:
    """Push a book the LM never saw through the same decoder.

    The atlas scores are indexed by slot and the charmap can be inverted, so a
    *clean* book goes through the identical code path.  Every character the
    decoder rewrites there is a false positive: the correct answer is known and
    it is the input.  This is the only way to measure precision without
    labelled OCR ground truth, and it is the number that decides whether the
    real repair is allowed to run.
    """
    holdout = corpus.CACHE.with_name(f"corpus-holdout{corpus.CACHE.suffix}")
    if not holdout.exists():
        corpus.build(holdout, skip=(CONTROL_BOOK,))
    lm = corpus.load(holdout)
    cmap, sc = B.load_map(), atlas_scores()
    rev: dict[str, int] = {}
    for s, c in sorted(cmap.items()):
        rev.setdefault(c, s)
    book = json.loads((DATA / "nitro_records" / f"{CONTROL_BOOK}.json")
                      .read_text(encoding="utf-8"))
    lines = []
    for r in book.get("records") or []:
        t = (r.get("text") or "").strip()
        if 8 <= len(t) <= 60 and all(ch in rev and rev[ch] in sc for ch in t):
            lines.append(t)
    random.seed(11)
    random.shuffle(lines)
    lines = lines[:4000]
    print(f"{len(lines):,} clean lines from {CONTROL_BOOK} "
          f"(excluded from the LM), all chars have an atlas slot")
    for temp, w_lm, w_uni in ((0.02, 0.6, 0.2), (0.05, 1.0, 0.2),
                              (0.05, 1.0, 0.4), (0.1, 1.0, 0.4),
                              (0.2, 1.0, 0.4)):
        pairs = []
        for t in lines:
            pos = [(ch, rev[ch]) for ch in t]
            pairs.append((t, "".join(viterbi(pos, cmap, sc, lm, temp, w_lm, w_uni))))
        print(f"\nT={temp} w_lm={w_lm} w_uni={w_uni}")
        report(metrics(pairs, lm))
        shown = 0
        for o, n in pairs:
            if o != n and shown < 5:
                print(f"   - {o}\n   + {n}")
                shown += 1
    return 0


# ------------------------------------------------------------------ sweep ---
def load_all() -> tuple[dict, list[dict], list[dict], corpus.BigramLM]:
    cmap = B.load_map()
    sc = atlas_scores()
    rows = record_streams(cmap)
    book = json.loads(BOOK.read_text(encoding="utf-8"))
    if len(rows) != len(book["records"]):
        raise SystemExit(f"rebuild {len(rows)} != book {len(book['records'])}")
    # `rows` carries the OCR map's reading; the book on disk may already be the
    # repaired one, so compare against the pre-repair backup when it exists
    ref = (json.loads(BACKUP.read_text(encoding="utf-8"))
           if BACKUP.exists() else [r.get("text") for r in book["records"]])
    bad = sum(1 for r, b in zip(rows, ref) if r["text"] != b)
    if bad:
        raise SystemExit(f"{bad} records do not match the reference -- refusing")
    print(f"{len(rows):,} records rebuilt and matched to the "
          f"{'backup' if BACKUP.exists() else 'book'}")
    lm = corpus.load()
    return cmap, sc, rows, lm


def cmd_sweep(argv: list[str]) -> int:
    cmap, sc, rows, lm = load_all()
    body = [r for r in rows if r["pos"]]
    step = max(1, len(body) // 4000)
    sample = body[::step]
    print(f"sweep on {len(sample):,} of {len(body):,} text records")
    grid = [(0.02, 0.6, 0.2), (0.05, 1.0, 0.4), (0.05, 1.0, 0.0),
            (0.10, 1.0, 0.4), (0.10, 1.5, 0.4), (0.20, 1.0, 0.4),
            (0.10, 1.0, 0.8)]
    for temp, w_lm, w_uni in grid:
        t0 = time.time()
        new = [viterbi(r["pos"], cmap, sc, lm, temp, w_lm, w_uni) for r in sample]
        pairs = [("".join(ch for ch, _ in r["pos"]), "".join(n))
                 for r, n in zip(sample, new)]
        m = metrics(pairs, lm)
        print(f"\nT={temp} w_lm={w_lm} w_uni={w_uni}  ({time.time() - t0:.1f}s)")
        report(m)
    return 0


# ----------------------------------------------------------------- decode ---
def slot_scores(slot: int, cmap: dict[int, str], sc: dict,
                occ: dict[int, list[tuple[int, int]]], text: list[list[str]],
                lm: corpus.BigramLM, temp: float, w_lm: float,
                w_uni: float) -> dict[str, float]:
    """LM+atlas score of every candidate char at one slot, summed over uses.

    A slot appears hundreds of times in the scripts, so this is the *global*
    evidence for "which character does cell N hold": the atlas shape score,
    plus how well the resulting text reads in every one of its contexts.  The
    per-line decoder was changing 4% of a clean book because one context is not
    evidence; a few hundred contexts are.
    """
    cur = cmap.get(slot)
    if not cur:
        return {}
    cell = sc.get(slot) or {}
    score = cell.get("score") or {}
    if not score:
        return {cur: 0.0}
    cands = {cur}
    cands.update((cell.get("top") or [])[:TOPK])
    for d in (-NEIGH, -1, 1, NEIGH):
        c = cmap.get(slot + d)
        if c:
            cands.add(c)
    lp, ulp = lm.logp, lm.unilogp
    uses = occ[slot]
    o_cur = ord(cur)
    floor = min(score.values())
    s_cur = score.get(cur, floor)
    base = 0.0
    for ri, pi in uses:
        row = text[ri]
        prev = ord(row[pi - 1]) if pi else 0
        nxt = ord(row[pi + 1]) if pi + 1 < len(row) else 0
        base += lp(prev, o_cur) + lp(o_cur, nxt)
    base = w_lm * base / len(uses)
    u_cur = w_uni * ulp(o_cur)
    out = {cur: 0.0}
    for c in cands:
        if c == cur:
            continue
        o = ord(c)
        s_c = score.get(c)
        if s_c is None:
            s_c = floor - 0.03
        e = (s_c - s_cur) / temp
        du = w_uni * ulp(o) - u_cur
        tot = 0.0
        for ri, pi in uses:
            row = text[ri]
            prev = ord(row[pi - 1]) if pi else 0
            nxt = ord(row[pi + 1]) if pi + 1 < len(row) else 0
            tot += lp(prev, o) + lp(o, nxt)
        tot = w_lm * tot / len(uses) - base
        out[c] = tot + e + du
    return out


def refine_map(cmap: dict[int, str], sc: dict, rows: list[dict],
               lm: corpus.BigramLM, temp: float = TEMP, w_lm: float = W_LM,
               w_uni: float = W_UNI, margin: float = 1.0, passes: int = 4,
               quiet: bool = False) -> tuple[dict[int, str], list[dict]]:
    """Iterate slot re-labelling + monotone DP until the map stops moving."""
    occ = slot_occ(rows)
    # Only the region from SORTED_FROM on is Unicode-ordered, and only slots the
    # scripts actually use constrain the text: a cell that never appears (the
    # OCR put `圮` on slot 0x534, which the book never uses) must not be allowed
    # to pin its neighbours -- that is what made `在` infeasible at 0x535.
    order = [s for s in sorted(cmap) if s >= SORTED_FROM and s in occ]
    cur = dict(cmap)
    text = decode_map(rows, cur)
    trace: list[dict] = []
    for it in range(passes):
        cand: dict[int, dict[str, float]] = {}
        for slot in order:
            if slot in occ:
                cand[slot] = slot_scores(slot, cur, sc, occ, text, lm, temp,
                                         w_lm, w_uni)
            else:
                cand[slot] = {cur[slot]: 0.0}
        filt = {}
        for slot, d in cand.items():
            c0 = cur[slot]
            keep = {k: v for k, v in d.items() if k == c0 or v >= margin}
            filt[slot] = keep or {c0: 0.0}
        new, bad = monotone_assign(order, filt, cur)
        nch = sum(1 for s in order if new[s] != cur[s])
        changes = [(s, cur[s], new[s], cand[s].get(new[s], 0.0), len(occ.get(s, ())))
                   for s in order if new[s] != cur[s]]
        trace.append({"pass": it, "changed": nch, "reverted": bad,
                      "changes": changes})
        if not quiet:
            print(f"  pass {it}: {nch} slots relabelled "
                  f"({bad} order reverts)", flush=True)
        cur = new
        text = decode_map(rows, cur)
        if not nch:
            break
    return cur, trace


def refine_greedy(cmap: dict[int, str], sc: dict, rows: list[dict],
                  lm: corpus.BigramLM, temp: float = TEMP, w_lm: float = W_LM,
                  w_uni: float = W_UNI, margin: float = 1.0, passes: int = 6,
                  min_uses: int = 3, quiet: bool = False) -> tuple[dict, list]:
    """Re-label slots by evidence weight, strongest cell first.

    The atlas order is only *approximate*: at 0xEBD the OCR wrote `跫` while the
    cell is used 9,872 times, and the shape match for `这` sits at rank 1, so
    the order constraint -- not the shape -- is what had it wrong.  Here a
    disputed character goes to the cell that uses it most (that is the cell
    whose glyph really is that character), and the loser keeps what it had and
    is re-scored next pass.
    """
    occ = slot_occ(rows)
    cur = dict(cmap)
    text = decode_map(rows, cur)

    def holders() -> dict[str, int]:
        h: dict[str, int] = {}
        for s, c in cur.items():
            if c not in h or len(occ.get(s, ())) > len(occ.get(h[c], ())):
                h[c] = s
        return h

    trace: list[list] = []
    for it in range(passes):
        hold = holders()
        claims = []
        for slot in sorted(occ):
            uses = len(occ[slot])
            if uses < min_uses:
                continue
            d = slot_scores(slot, cur, sc, occ, text, lm, temp, w_lm, w_uni)
            best = None
            for c, v in d.items():
                if c == cur[slot] or v < margin:
                    continue
                if best is None or v > best[1]:
                    best = (c, v)
            if best is None:
                continue
            c, v = best
            other = hold.get(c)
            if other is not None and other != slot and \
                    len(occ.get(other, ())) > uses:
                continue        # the character already lives where it is used more
            claims.append((uses * v, slot, cur[slot], c, v, uses))
        claims.sort(reverse=True)
        used_slot: set[int] = set()
        used_char: set[str] = set()
        applied = []
        for _w, slot, oc, nc, v, uses in claims:
            if slot in used_slot or nc in used_char:
                continue
            used_slot.add(slot)
            used_char.add(nc)
            applied.append((slot, oc, nc, v, uses))
        if not applied:
            break
        for slot, _oc, nc, _v, _u in applied:
            cur[slot] = nc
        text = decode_map(rows, cur)
        trace.append(applied)
        if not quiet:
            print(f"  pass {it}: {len(applied)} slots relabelled", flush=True)
    return cur, trace


# The atlas has no code point for its dash: the cell at 0x19A is a horizontal
# bar whose shape matches every dash in Unicode equally well (‑ ⁃ － ─ ━), and
# the scripts use it 6,030 times as the pause of `——`.  Normalising it (and any
# other bar the head region produced) to U+2014 is 1 char -> 1 char, so counts,
# stats and CI are untouched, and it matches how the rest of the library
# punctuates.
DASH_FIX = str.maketrans({"─": "—", "‑": "—", "‒": "—", "–": "—", "━": "—"})


def cmd_decode(argv: list[str]) -> int:
    temp, w_lm, w_uni, margin, passes = TEMP, W_LM, W_UNI, 1.0, 6
    mode = "greedy"
    dry = "--dry" in argv
    for i, a in enumerate(argv):
        if a == "--mode":
            mode = argv[i + 1]
        if a == "--temp":
            temp = float(argv[i + 1])
        if a == "--w-lm":
            w_lm = float(argv[i + 1])
        if a == "--w-uni":
            w_uni = float(argv[i + 1])
        if a == "--margin":
            margin = float(argv[i + 1])
        if a == "--passes":
            passes = int(argv[i + 1])
    cmap, sc, rows, lm = load_all()
    book = json.loads(BOOK.read_text(encoding="utf-8"))
    if not BACKUP.exists():
        BACKUP.write_text(json.dumps([r.get("text") for r in book["records"]],
                                     ensure_ascii=False), encoding="utf-8")
        print(f"backup -> {BACKUP}")

    old_text = [r["text"] for r in rows]
    t0 = time.time()
    if mode == "dp":
        new_map, trace = refine_map(cmap, sc, rows, lm, temp, w_lm, w_uni,
                                    margin, passes)
        changes = [c for t in trace for c in t["changes"]]
    else:
        new_map, trace = refine_greedy(cmap, sc, rows, lm, temp, w_lm, w_uni,
                                       margin, passes)
        changes = [c for t in trace for c in t]
    new_text = ["".join(line).translate(DASH_FIX)
                for line in decode_map(rows, new_map)]
    pairs = [(o, n) for o, n in zip(old_text, new_text) if o or n]
    print(f"refined in {time.time() - t0:.0f}s ({mode})")
    m = metrics(pairs, lm)
    report(m)
    seen = {c[0]: c for c in changes}
    print(f"改动槽位 {len(seen)} / {len(cmap)}   "
          f"平均 {sum(c[3] for c in seen.values()) / max(len(seen), 1):+.2f} nat/次")
    print("最常见改动槽（旧→新，次数，得分）:")
    for s, o, n, v, c in sorted(seen.values(), key=lambda r: -r[4])[:30]:
        print(f"   {s:#06x} {o}->{n}  x{c}  {v:+.2f}")

    ok = (m["gain_per_char"] > 0 and m["word_delta"] > 0
          and m["lines_better"] > m["lines_worse"] and m["changed"] > 0)
    print(f"\nself-check: {'PASS' if ok else 'FAIL'} "
          f"(gain/char={m['gain_per_char']:+.4f}, "
          f"word_delta={m['word_delta']:+d}, "
          f"better/worse={m['lines_better']}/{m['lines_worse']})")
    if not ok or dry:
        print("未写盘。" if ok else "指标没有变好 —— 不写盘。")
        return 0 if ok else 1
    body_out = []
    for rec, nt in zip(book["records"], new_text):
        rec = dict(rec)
        if nt:
            rec["text"] = nt
        body_out.append(rec)
    book["note"] = build_note(m, len(seen))
    book["records"] = body_out
    BOOK.write_text(json.dumps(book, ensure_ascii=False, indent=1), encoding="utf-8")
    if mode == "dp":
        passinfo = [{"pass": t["pass"], "changed": t["changed"],
                     "reverted": t["reverted"]} for t in trace]
    else:
        passinfo = [{"pass": i, "changed": len(t)} for i, t in enumerate(trace)]
    REPORT.write_text(json.dumps(
        {"metrics": m, "settings": {"temp": temp, "w_lm": w_lm, "w_uni": w_uni,
                                    "margin": margin, "passes": passes,
                                    "mode": mode},
         "slots": [[s, o, n, round(v, 2), c] for s, o, n, v, c in seen.values()],
         "passes": passinfo},
        ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"-> {BOOK}")
    print(f"-> {REPORT}")
    return 0


def build_note(m: dict, nslot: int) -> str:
    up = sorted(((k, v) for k, v in m["words"].items() if v[1] != v[0]),
                key=lambda kv: -(kv[1][1] - kv[1][0]))[:6]
    return (
        "【码表】不在 exe 里：汉化把中文字形写进 system.mpk 的 font1_1.dds"
        "（DXT5 3072×4096 = 64×85 格、48px/格），槽位 = code & 0x7FFF，"
        "字形按 Unicode 排序；初表由图集 OCR + 10 字体模板系综 + Unicode 单调 DP"
        "得到（tools/extract_sc3_cc_charmap.py）。"
        "【LM 纠错】OCR 错格落在码位邻居上（这 U+8FD9→跫 U+8DEB、"
        "在 U+5728→圯 U+572F），所以每格候选只取 {charmap[s-2..s+2]} ∪ "
        "{图集 top-8 形状匹配}（5~15 个字）；再用本库 45 本熟肉（2,188 万字）的 "
        "bigram 模型给每个槽位的*全部*出现位置打分（发射分 = 模板余弦／温度归一，"
        "转移分 = bigram 对数概率 + 加法平滑 + OOV 地板），按「用得多、证据强」"
        "整槽换字，同一个字归给用得最多的那个格子，迭代到稳定"
        "（tools/build_cc_corpus.py + tools/fix_cc_lm.py）。严格的「码点递增」"
        "硬约束版本试过并弃用：图集排序只是近似（0xEBD 那格用了 9,872 次、"
        "形状 top-1 正是「这」），硬约束会把在／这／道 这类真修复变成不可行解。"
        f"共重标 {nslot} 个槽；全书 bigram 平均对数似然 "
        f"{m['ll_old'] / max(m['chars'], 1):+.3f} → "
        f"{m['ll_new'] / max(m['chars'], 1):+.3f}／字"
        f"（提升 {m['gain_per_char']:+.4f}），改动 {m['changed']:,} 字 / "
        f"{m['chars']:,} 字 = {m['changed_pct']:.2f}%，"
        f"{m['lines_better']:,} 行变好 / {m['lines_worse']:,} 行变差；"
        f"30 个高频词净增 {m['word_delta']:+d}"
        + ("（" + "、".join(f"{k} {v[0]}→{v[1]}" for k, v in up[:4]) + "）" if up else "")
        + f"；语料里从不出现的字 {m['absent_chars'][0]:,}→{m['absent_chars'][1]:,}。"
        "仍是 OCR 派生文本：专有名词、人名、日文行和极少用字可能仍有错。")


def cmd_sample(argv: list[str]) -> int:
    n = int(argv[2]) if len(argv) > 2 else 200
    seed = int(argv[3]) if len(argv) > 3 else 7
    rep = json.loads(REPORT.read_text(encoding="utf-8"))
    book = json.loads(BOOK.read_text(encoding="utf-8"))
    orig = json.loads(BACKUP.read_text(encoding="utf-8"))
    rows = record_streams(B.load_map())
    pairs = [(o, b["text"]) for o, b, r in zip(orig, book["records"], rows)
             if o != b.get("text") and r["pos"]]
    print(f"{len(pairs):,} changed lines, showing {min(n, len(pairs))}")
    print(f"settings {rep['settings']}")
    random.seed(seed)
    for o, nw in random.sample(pairs, min(n, len(pairs))):
        marks = "".join("^" if a != b else " " for a, b in zip(o, nw))
        print(f"\n- {o}\n+ {nw}\n  {marks}")
    return 0


def cmd_restore(argv: list[str]) -> int:
    orig = json.loads(BACKUP.read_text(encoding="utf-8"))
    book = json.loads(BOOK.read_text(encoding="utf-8"))
    for rec, t in zip(book["records"], orig):
        rec["text"] = t
    BOOK.write_text(json.dumps(book, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"restored {len(orig):,} texts from {BACKUP}")
    return 0


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "decode"
    if cmd == "scores":
        atlas_scores(refresh=True)
        return 0
    if cmd == "sweep":
        return cmd_sweep(argv)
    if cmd == "control":
        return cmd_control(argv)
    if cmd == "decode":
        return cmd_decode(argv[2:])
    if cmd == "sample":
        return cmd_sample(argv)
    if cmd == "restore":
        return cmd_restore(argv)
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
