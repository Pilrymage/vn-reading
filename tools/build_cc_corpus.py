#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""022-Chaos;Child -- Chinese corpus + bigram LM for the atlas-OCR repair.

The only thing the library has that the atlas does not is **a lot of correct
Chinese prose**: every book under `data/nitro_records` tagged `熟肉` is a
hand-checked (or at least game-shipped) translation of the same genre and era.
That is ~21.6M characters, and it is exactly what a character-level language
model needs to tell `这` from `跫`.

    python build_cc_corpus.py                # count, prune, cache
    python build_cc_corpus.py --stats        # what is in the cache
    python build_cc_corpus.py --self-test    # cache round-trip + sample scores

Design notes:

* **Unigram** over every codepoint, no filtering -- a char's frequency is what
  distinguishes a real glyph from an OCR slip (`跫` is ~50x rarer than `这`).
* **Bigram** keys are `ord(a) << 16 | ord(b)`, i.e. one int per pair, counted
  with a `Counter` per book.  The counter is pruned to `count > 1` whenever it
  passes 4M entries, which keeps peak memory near 1 GB on a 36M-char corpus
  while losing only hapax pairs -- precisely the ones the LM will treat as OOV
  anyway.
* The cache keeps the **top 400k** bigrams (rank ~400k is where the count drops
  to a handful and the probability is already at the smoothing floor).
* `BigramLM` turns counts into log-probabilities with add-alpha smoothing and a
  per-context floor, which is the transition score the Viterbi decoder wants.

The cache lands outside the repo by default (it is derived data, ~15 MB, and
nothing else reads it); `--cache` points it anywhere.
"""
from __future__ import annotations

import json
import math
import os
import pickle
import sys
import time
from collections import Counter
from pathlib import Path

RECORDS = Path(__file__).resolve().parent.parent / "data" / "nitro_records"
TAG = "熟肉"
SKIP_TREE = True          # `*-tree.json` is the same book again, as a tree
TOP_N = 400_000
PRUNE_AT = 4_000_000
SEP = "\x00"              # joins one record's text to the next inside a book
CACHE = Path(os.environ.get("TEMP", ".")) / "cc_lm" / "corpus.pkl"


# ------------------------------------------------------------------ build ---
def books(exclude: str = "022") -> list[Path]:
    out = []
    for f in sorted(RECORDS.glob("*.json")):
        if exclude and f.name.startswith(exclude):
            continue
        if SKIP_TREE and "-tree" in f.name:
            continue
        out.append(f)
    return out


def join_book(path: Path) -> tuple[str, str] | None:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if (d.get("tag") or "") != TAG:
        return None
    texts = [r.get("text") or "" for r in d.get("records") or []]
    texts = [t for t in texts if t]
    return SEP.join(texts), d.get("root") or path.stem


def add_book(uni: Counter, bi: Counter, text: str) -> tuple[int, int]:
    """Count unigrams/bigrams of one book (records separated by SEP)."""
    import numpy as np

    cp = np.frombuffer(text.encode("utf-32-le"), dtype="<u4")
    keep = cp < 0x20000
    hi = cp[~keep]
    if hi.size:
        for v, c in zip(*np.unique(hi, return_counts=True)):
            uni[int(v)] += int(c)
    bc = np.bincount(cp[keep], minlength=0x20000)
    nz = np.nonzero(bc)[0]
    for v, n in zip(nz.tolist(), bc[nz].tolist()):
        uni[v] += n
    a, b = cp[:-1], cp[1:]
    ok = (a > 0x1F) & (b > 0x1F)
    codes = (a[ok].astype(np.int64) << 16) | b[ok].astype(np.int64)
    bi.update(codes.tolist())
    return int(cp.size), int(codes.size)


def build(cache: Path = CACHE, top_n: int = TOP_N, skip: tuple[str, ...] = (),
          exclude: str = "022") -> int:
    t0 = time.time()
    uni: Counter = Counter()
    bi: Counter = Counter()
    total = tokens = 0
    used: list[str] = []
    for path in books(exclude):
        if any(path.name.startswith(s) for s in skip):
            continue
        got = join_book(path)
        if got is None:
            continue
        text, root = got
        n, m = add_book(uni, bi, text)
        total += n
        tokens += m
        used.append(f"{root}:{n}")
        if len(bi) > PRUNE_AT:
            before = len(bi)
            bi = Counter({k: v for k, v in bi.items() if v > 1})
            print(f"  prune {before} -> {len(bi)} bigrams", flush=True)
        if len(used) % 10 == 0:
            print(f"  {len(used):3d} books  {total / 1e6:6.2f}M chars  "
                  f"{len(bi) / 1e6:5.2f}M distinct bigrams  "
                  f"{time.time() - t0:5.1f}s", flush=True)
    uni_d = {k: v for k, v in uni.items() if k and v > 0}
    top = dict(Counter(bi).most_common(top_n))
    covered = sum(top.values())
    print(f"corpus {total} chars over {len(used)} books "
          f"({sum(v for k, v in uni_d.items()):,} in unigrams)")
    print(f"  distinct bigrams seen {len(bi):,}; kept top {len(top):,} "
          f"covering {100 * covered / max(tokens, 1):.2f}% of {tokens:,} tokens")
    print(f"  distinct chars {len(uni_d):,}")
    cache.parent.mkdir(parents=True, exist_ok=True)
    blob = {"chars": total, "bigram_tokens": tokens, "uni": uni_d, "bi": top,
            "books": used, "top_n": top_n}
    cache.write_bytes(pickle.dumps(blob, protocol=4))
    print(f"-> {cache}  ({cache.stat().st_size / 1e6:.1f} MB, "
          f"{time.time() - t0:.1f}s)")
    return 0


# --------------------------------------------------------------------- LM ---
class BigramLM:
    """Char bigram model over the corpus, ready for Viterbi transitions.

    `logp(a, b)` is add-alpha smoothed `log P(b|a)`; a pair outside the cached
    top-N backs off to a per-context floor (never better than `floor_cap`),
    which is what makes an OCR slip like `全神豚注` cost far more than
    `全神贯注`.
    """

    ALPHA = 0.35
    FLOOR_CAP = -9.0          # a frequent context must not punish rare words

    def __init__(self, uni: dict[int, int], bi: dict[int, int]):
        self.uni = uni
        self.bi = bi
        self.V = max(len(uni), 1)
        self.tot = sum(uni.values()) or 1
        self.lp = {k: math.log((v + self.ALPHA) /
                               (uni.get(k >> 16, 0) + self.ALPHA * self.V))
                   for k, v in bi.items()}
        self._floor: dict[int, float] = {}

    def floor(self, a: int) -> float:
        f = self._floor.get(a)
        if f is None:
            f = math.log(self.ALPHA / (self.uni.get(a, 0) + self.ALPHA * self.V))
            f = max(f, self.FLOOR_CAP)
            self._floor[a] = f
        return f

    def logp(self, a: int, b: int) -> float:
        """log P(b | a); a == 0 means "start of line" (no context)."""
        if not a or not b:
            return 0.0
        v = self.lp.get((a << 16) | b)
        return self.floor(a) if v is None else v

    def unilogp(self, c: int) -> float:
        return math.log((self.uni.get(c, 0) + self.ALPHA) /
                        (self.tot + self.ALPHA * self.V))

    def sentence(self, text: str) -> float:
        """Total bigram log-likelihood of one line (the self-check metric)."""
        prev = 0
        s = 0.0
        for ch in text:
            c = ord(ch)
            if not c:
                continue
            s += self.logp(prev, c)
            prev = c
        return s


def load(cache: Path = CACHE) -> BigramLM:
    blob = pickle.loads(Path(cache).read_bytes())
    return BigramLM(blob["uni"], blob["bi"])


def cmd_stats(cache: Path = CACHE) -> int:
    blob = pickle.loads(Path(cache).read_bytes())
    uni, bi = blob["uni"], blob["bi"]
    print(f"cache {cache} ({Path(cache).stat().st_size / 1e6:.1f} MB)")
    print(f"  books {len(blob['books'])}, chars {blob['chars']:,}, "
          f"bigram tokens {blob['bigram_tokens']:,}")
    print(f"  unigrams {len(uni):,}, bigrams {len(bi):,} (top_n {blob['top_n']:,})")
    cs = sorted(uni.items(), key=lambda kv: -kv[1])
    print("  most common: " + "".join(chr(k) for k, _ in cs[:40]))
    for w in ("什么", "因为", "这样", "自己", "没有", "知道"):
        print(f"  {w}: "
              + " ".join(f"{c}:{uni.get(ord(c), 0):,}" for c in w)
              + f"  bigrams "
              + " ".join(f"{w[i:i + 2]}:{bi.get((ord(w[i]) << 16) | ord(w[i + 1]), 0):,}"
                         for i in range(len(w) - 1)))
    return 0


def cmd_self_test(cache: Path = CACHE) -> int:
    lm = load(cache)
    print(f"V={lm.V:,} floor(的)={lm.floor(ord('的')):.2f} "
          f"cap={lm.FLOOR_CAP}")
    pairs = [("这", "样"), ("跫", "样"), ("我", "们"), ("我", "蜇"),
             ("不", "错"), ("不", "锗"), ("全", "神"), ("贯", "注"),
             ("豚", "注"), ("言", "喻"), ("觎", "喻")]
    for a, b in pairs:
        print(f"  {a}|{b}  logp={lm.logp(ord(a), ord(b)):7.2f}")
    for s in ("全神贯注地看着她。", "全神豚注地看着她。",
              "这样的情况我见过。", "跫样的情况我见过。",
              "她的话不言而喻。", "她的话不觎而喻。"):
        print(f"  sentence {lm.sentence(s):9.2f}  {s}")
    return 0


def main(argv: list[str]) -> int:
    cache = CACHE
    if "--cache" in argv:
        cache = Path(argv[argv.index("--cache") + 1])
    skip: list[str] = []
    for i, a in enumerate(argv):
        if a == "--skip":
            skip.append(argv[i + 1])
    if skip:
        cache = cache.with_name(f"{cache.stem}-holdout{cache.suffix}")
        print(f"holdout: skipping {skip} -> {cache}")
    if "--stats" in argv:
        return cmd_stats(cache)
    if "--self-test" in argv:
        return cmd_self_test(cache)
    return build(cache, skip=tuple(skip))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
