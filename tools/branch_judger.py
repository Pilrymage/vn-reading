#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""LLM-backed semantic branch/near-duplicate judger via local `magpie` (`deepseek-flash`).

Pre-screens candidate node pairs within a StoryGraphDB book using line-level
SequenceMatcher similarity (`line_sim >= 0.40`) and character 2-gram Dice
similarity (`char_sim >= 0.45`), checks persistent SQLite cache
(`branch_judgments`), and calls local `magpie` (`auto/ds` / DeepSeek Flash)
with concurrent workers for any uncached pairs.

Supports `--no-llm` / offline fallback to cached judgments or heuristic
thresholds without failing compilation.
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Iterable

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from story_graph import DEFAULT_DB_PATH, StoryGraphDB  # noqa: E402

TEXT_KINDS = {"speech", "narration", "choice", "text"}
VALID_MERGE_MODES = {"merge_diff", "keep_separate"}

SYSTEM_PROMPT = """你是一名专门处理视觉小说（Visual Novel）多分支文本合并的剧本编辑判别器。
给定同一部作品中的两个剧本节点（节点 A 与节点 B）的相似度指标与文本节选，你需要判断它们是否属于“同一幕剧本的微调版 / 不同汉化译者的重译版”，从而决定在合订本中如何处理。

请严格返回如下格式的单个 JSON 对象（不要输出任何额外解释或 markdown 标记）：
{"same_source": true 或 false, "merge_mode": "merge_diff" 或 "keep_separate", "reason": "简短中文理由（30字以内）"}

判定准则：
1. "merge_mode": "merge_diff"（此时 "same_source" 必须为 true）：
   - 两段本质上是同一幕剧本的微调版或不同译者的重译版（主体情节、对话对象、场景走向一致，仅存在措辞/译法差异、局部增删若干句、或后半段小幅分支改写）。
   - 适合合并共享主干，只把实质剧情差异作为【条件差分】列出。
2. "merge_mode": "keep_separate"（此时 "same_source" 为 false，或虽有少量套话相似但主体剧情不同）：
   - 两段是完全不同的剧情事件、不同日期/不同角色的独立路线发展，只是碰巧日常套话、背景描写或开场白相似。
   - 应各自保留完整输出，避免误删剧情。"""

DIFF_HUNK_SYSTEM_PROMPT = """你是一名专门处理视觉小说（Visual Novel）多分支同源剧本合并的语义编辑判别器。
给定同一幕剧本中“A（基准版）”与“B（变体版）”成对出现的若干个局部差分片段，你需要逐一判断每对片段：
- same_meaning: true  —— A 与 B 描述的是同一件事、同一句话的同义改写、语序微调或不同汉化译者的措辞差异（可以安全丢弃 B，仅保留 A）。
- same_meaning: false —— B 包含了实质不同的剧情信息、新对话、新动作/心理描写、事件结果差异或角色态度/立场变化（必须保留 B 作为条件差分）。

请严格返回如下格式的单个 JSON 对象（不要输出任何额外解释或 markdown 标记，id 必须覆盖输入中的所有编号）：
{"results": [{"id": 0, "same_meaning": true}, {"id": 1, "same_meaning": false}]}"""


def _magpie_config_dir() -> Path:
    return Path.home() / ".config" / "magpie"


def discover_magpie_config(model_override: str | None = None) -> dict[str, str] | None:
    """Discover local magpie gateway URL, API key, and model ID.

    Checks environment variables (`MAGPIE_BASE_URL`, `MAGPIE_API_KEY`,
    `MAGPIE_MODEL`) first, then `~/.config/magpie/gateway.json` and
    `~/.config/magpie/caller-keys.json`. Returns None if incomplete.
    """
    base_url = (os.environ.get("MAGPIE_BASE_URL") or "").strip().rstrip("/")
    api_key = (os.environ.get("MAGPIE_API_KEY") or "").strip()
    env_model = (os.environ.get("MAGPIE_MODEL") or "").strip()
    resolved_model = (model_override or env_model or "").strip()

    cfg_dir = _magpie_config_dir()
    if not base_url:
        gw_path = cfg_dir / "gateway.json"
        if gw_path.is_file():
            try:
                gw = json.loads(gw_path.read_text(encoding="utf-8"))
                addr = str(gw.get("addr") or "").strip()
                if addr:
                    base_url = addr if addr.startswith(("http://", "https://")) else f"http://{addr}"
                    base_url = base_url.rstrip("/")
            except (OSError, json.JSONDecodeError):
                pass

    caller_model = ""
    if not api_key or not resolved_model or resolved_model == "deepseek-flash":
        ck_path = cfg_dir / "caller-keys.json"
        if ck_path.is_file():
            try:
                entries = json.loads(ck_path.read_text(encoding="utf-8"))
                if isinstance(entries, list):
                    chosen = None
                    for item in entries:
                        if not isinstance(item, dict):
                            continue
                        name = str(item.get("name") or "").lower()
                        models = [str(m) for m in (item.get("models") or []) if m]
                        if ("deepseek" in name and "flash" in name) or "auto/ds" in models:
                            chosen = item
                            break
                    if chosen is None:
                        for item in entries:
                            if isinstance(item, dict) and item.get("secret"):
                                chosen = item
                                break
                    if chosen:
                        if not api_key:
                            api_key = str(chosen.get("secret") or "").strip()
                        models = [str(m) for m in (chosen.get("models") or []) if m]
                        if models:
                            caller_model = models[0]
            except (OSError, json.JSONDecodeError):
                pass

    if not resolved_model or resolved_model == "deepseek-flash":
        resolved_model = caller_model or "auto/ds"

    if not base_url or not api_key:
        return None
    return {
        "base_url": base_url,
        "api_key": api_key,
        "model": resolved_model,
    }


def _extract_json_object(raw: str) -> dict[str, Any]:
    """Extract a JSON object from raw LLM output (stripping markdown fences)."""
    txt = (raw or "").strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", txt)
        txt = re.sub(r"\s*```$", "", txt).strip()
    try:
        parsed = json.loads(txt)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    m = re.search(r"\{[\s\S]*\}", txt)
    if m:
        parsed = json.loads(m.group(0))
        if isinstance(parsed, dict):
            return parsed
    raise ValueError(f"No valid JSON object in response: {raw[:200]!r}")


def _post_chat_completion(
    cfg: dict[str, str],
    messages: list[dict[str, str]],
    *,
    timeout: float = 60.0,
    max_tokens: int = 2048,
) -> dict[str, Any]:
    url = f"{cfg['base_url']}/v1/chat/completions"
    payload = {
        "model": cfg["model"],
        "messages": messages,
        "temperature": 0,
        "max_tokens": max_tokens,
        "reasoning_effort": "low",
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {cfg['api_key']}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def probe_magpie(model_override: str | None = None, timeout: float = 20.0) -> dict[str, Any]:
    """Send a minimal JSON probe to local magpie `deepseek-flash` (`auto/ds`)."""
    cfg = discover_magpie_config(model_override=model_override)
    if cfg is None:
        raise RuntimeError(
            "Cannot discover local magpie config (missing gateway.json/caller-keys.json and MAGPIE_* env vars)"
        )
    resp = _post_chat_completion(
        cfg,
        [{"role": "user", "content": 'Reply strictly with a single JSON object: {"ok": true}'}],
        timeout=timeout,
        max_tokens=150,
    )
    choices = resp.get("choices") or []
    content = ""
    if choices:
        content = str((choices[0].get("message") or {}).get("content") or "")
    parsed = _extract_json_object(content)
    return {
        "base_url": cfg["base_url"],
        "request_model": cfg["model"],
        "response_model": resp.get("model") or cfg["model"],
        "parsed": parsed,
    }


def extract_node_lines(node: dict[str, Any]) -> list[str]:
    """Extract normalized non-empty text lines from a node's records."""
    lines: list[str] = []
    for r in node.get("records") or []:
        if r.get("kind", "text") not in TEXT_KINDS:
            continue
        txt = re.sub(r"\s+", " ", (r.get("text") or "").strip())
        if not txt:
            continue
        spk = (r.get("speaker") or "").strip()
        lines.append(f"{spk}：{txt}" if spk else txt)
    return lines


def _char_bigrams(text: str) -> set[str]:
    if len(text) < 2:
        return {text} if text else set()
    return {text[i : i + 2] for i in range(len(text) - 1)}


def compute_pair_similarity(
    lines_a: list[str],
    bigrams_a: set[str],
    lines_b: list[str],
    bigrams_b: set[str],
) -> tuple[float, float]:
    """Return (line_sim, char_sim) where char_sim is character 2-gram Dice."""
    denom_bg = len(bigrams_a) + len(bigrams_b)
    char_sim = (2.0 * len(bigrams_a & bigrams_b) / denom_bg) if denom_bg else 0.0
    if not lines_a or not lines_b:
        return 0.0, char_sim
    # Quick upper bound for SequenceMatcher ratio on lines:
    # 2 * min(m, n) / (m + n) >= line_sim
    m, n = len(lines_a), len(lines_b)
    max_possible_line_sim = 2.0 * min(m, n) / (m + n)
    if max_possible_line_sim < 0.25 and char_sim < 0.35:
        return 0.0, char_sim
    line_sim = difflib.SequenceMatcher(None, lines_a, lines_b).ratio()
    return line_sim, char_sim


def find_candidate_pairs(
    nodes: dict[str, dict[str, Any]],
    *,
    min_lines: int = 10,
    min_line_sim: float = 0.40,
    min_char_sim: float = 0.45,
    extra_pairs: Iterable[tuple[str, str]] = (),
) -> list[dict[str, Any]]:
    """Screen all node pairs in `nodes` for near-duplicate candidates."""
    features: dict[str, tuple[list[str], set[str]]] = {}
    bg_postings: dict[str, list[str]] = defaultdict(list)

    for nid, node in nodes.items():
        lines = extract_node_lines(node)
        if not lines:
            continue
        bgs = _char_bigrams("".join(lines))
        features[nid] = (lines, bgs)
        if len(lines) >= min_lines:
            for bg in bgs:
                bg_postings[bg].append(nid)

    eligible_ids = sorted(nid for nid, (lines, _) in features.items() if len(lines) >= min_lines)
    max_df = max(40, int(0.40 * max(len(eligible_ids), 1)))
    pair_set: set[tuple[str, str]] = set()

    # Inverted bigram index prefilter to avoid O(N^2) SequenceMatcher work on unrelated nodes
    for nid in eligible_ids:
        lines_a, bgs_a = features[nid]
        if not bgs_a:
            continue
        overlap_counts: dict[str, int] = defaultdict(int)
        for bg in bgs_a:
            plist = bg_postings.get(bg)
            if not plist or len(plist) > max_df:
                continue
            for other in plist:
                if other > nid:
                    overlap_counts[other] += 1
        # Also include pairs with shared lines even if bigrams were common
        for other, cnt in overlap_counts.items():
            if cnt >= 6:
                pair_set.add((nid, other))

    # Fallback: if the book is small (<= 80 eligible nodes), also check any pair not caught by rare bigrams
    if len(eligible_ids) <= 80:
        for i, a in enumerate(eligible_ids):
            for b in eligible_ids[i + 1 :]:
                pair_set.add((a, b))

    candidates: dict[tuple[str, str], dict[str, Any]] = {}
    for a, b in sorted(pair_set):
        la, ba = features[a]
        lb, bb = features[b]
        line_sim, char_sim = compute_pair_similarity(la, ba, lb, bb)
        if line_sim >= min_line_sim or char_sim >= min_char_sim:
            candidates[(a, b)] = {
                "node_a": a,
                "node_b": b,
                "line_sim": round(line_sim, 4),
                "char_sim": round(char_sim, 4),
            }

    for u, v in extra_pairs:
        if u == v or u not in features or v not in features:
            continue
        a, b = (u, v) if u < v else (v, u)
        if (a, b) in candidates:
            continue
        la, ba = features[a]
        lb, bb = features[b]
        line_sim, char_sim = compute_pair_similarity(la, ba, lb, bb)
        if line_sim >= min_line_sim or char_sim >= min_char_sim:
            candidates[(a, b)] = {
                "node_a": a,
                "node_b": b,
                "line_sim": round(line_sim, 4),
                "char_sim": round(char_sim, 4),
            }

    return [candidates[k] for k in sorted(candidates)]


def _format_excerpt(lines: list[str], max_chars: int = 3000) -> str:
    if len(lines) <= 70:
        selected = lines
    else:
        head = lines[:25]
        mid_start = max(25, len(lines) // 2 - 7)
        mid = lines[mid_start : mid_start + 15]
        tail = lines[-20:]
        selected = (
            head
            + [f"...（省略中间 {mid_start - 25} 句）..."]
            + mid
            + [f"...（省略后段 {len(lines) - 20 - (mid_start + 15)} 句）..."]
            + tail
        )
    out: list[str] = []
    total = 0
    for ln in selected:
        if total + len(ln) + 1 > max_chars:
            out.append("...（后略）")
            break
        out.append(ln)
        total += len(ln) + 1
    return "\n".join(out)


def heuristic_judgment(
    node_a: str,
    node_b: str,
    line_sim: float,
    char_sim: float,
) -> dict[str, Any]:
    """Deterministic offline fallback when LLM is disabled or unreachable."""
    a, b = (node_a, node_b) if node_a <= node_b else (node_b, node_a)
    is_merge = (line_sim >= 0.50) or (char_sim >= 0.62)
    return {
        "node_a": a,
        "node_b": b,
        "line_sim": round(line_sim, 4),
        "char_sim": round(char_sim, 4),
        "same_source": bool(is_merge),
        "merge_mode": "merge_diff" if is_merge else "keep_separate",
        "model": "heuristic",
        "reason": (
            f"启发式回退判定（line_sim={line_sim:.2f}, char_sim={char_sim:.2f}）"
        ),
    }


def judge_pair_with_llm(
    cfg: dict[str, str],
    node_a_id: str,
    node_a: dict[str, Any],
    node_b_id: str,
    node_b: dict[str, Any],
    line_sim: float,
    char_sim: float,
    *,
    max_retries: int = 3,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """Call magpie `deepseek-flash` to judge a single candidate pair with retries."""
    lines_a = extract_node_lines(node_a)
    lines_b = extract_node_lines(node_b)
    title_a = (node_a.get("title") or node_a_id).strip()
    title_b = (node_b.get("title") or node_b_id).strip()

    user_prompt = (
        f"请判断以下两个剧本节点：\n"
        f"- 相似度指标：line_sim={line_sim:.3f}, char_sim={char_sim:.3f}\n"
        f"- 节点 A ({node_a_id} | 标题：{title_a} | 共 {len(lines_a)} 句)：\n"
        f"{_format_excerpt(lines_a)}\n\n"
        f"- 节点 B ({node_b_id} | 标题：{title_b} | 共 {len(lines_b)} 句)：\n"
        f"{_format_excerpt(lines_b)}\n"
    )
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]

    last_err: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            resp = _post_chat_completion(cfg, messages, timeout=timeout, max_tokens=2048)
            choices = resp.get("choices") or []
            if not choices:
                raise ValueError(f"Empty choices in magpie response: {resp}")
            content = str((choices[0].get("message") or {}).get("content") or "")
            parsed = _extract_json_object(content)

            mode = str(parsed.get("merge_mode") or "").strip()
            if mode not in VALID_MERGE_MODES:
                raise ValueError(f"Invalid merge_mode {mode!r} in {parsed}")
            same_src = bool(parsed.get("same_source"))
            if mode == "merge_diff":
                same_src = True
            reason = str(parsed.get("reason") or "").strip()[:120]
            model_used = str(resp.get("model") or cfg["model"])

            a, b = (node_a_id, node_b_id) if node_a_id <= node_b_id else (node_b_id, node_a_id)
            return {
                "node_a": a,
                "node_b": b,
                "line_sim": round(line_sim, 4),
                "char_sim": round(char_sim, 4),
                "same_source": same_src,
                "merge_mode": mode,
                "model": model_used,
                "reason": reason,
            }
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
            last_err = exc
            if attempt < max_retries:
                time.sleep(0.6 * attempt)

    raise RuntimeError(f"LLM judgment failed for ({node_a_id}, {node_b_id}): {last_err}")


def compute_hunk_hash(base_lines: list[str], var_lines: list[str]) -> str:
    """Compute a deterministic hash for a (base_lines, var_lines) diff hunk pair."""
    payload = ("\n".join(base_lines) + "\x00" + "\n".join(var_lines)).encode("utf-8")
    return hashlib.sha1(payload).hexdigest()[:16]


def heuristic_diff_hunk_same_meaning(
    base_lines: list[str], var_lines: list[str]
) -> bool:
    """Offline heuristic: isolated 1-2 line equal-length replacement -> True; long/insert -> False."""
    if not base_lines or not var_lines:
        return False
    if len(base_lines) <= 2 and len(var_lines) <= 2 and len(base_lines) == len(var_lines):
        return True
    return False


def _format_hunk_lines_for_prompt(lines: list[str], max_chars: int = 900) -> str:
    if not lines:
        return "（空）"
    out: list[str] = []
    total = 0
    for ln in lines[:12]:
        s = str(ln).strip()
        if total + len(s) + 1 > max_chars:
            out.append("...（后略）")
            break
        out.append(s)
        total += len(s) + 1
    if len(lines) > 12 and not (out and out[-1] == "...（后略）"):
        out.append(f"...（共 {len(lines)} 句）")
    return "\n".join(out)


def _judge_diff_hunk_batch_with_llm(
    cfg: dict[str, str],
    base_node: str,
    var_node: str,
    batch: list[dict[str, Any]],
    *,
    max_retries: int = 3,
    timeout: float = 60.0,
) -> tuple[dict[str, bool], str]:
    """Call magpie `deepseek-flash` once for a batch of diff hunks."""
    blocks: list[str] = []
    for idx, h in enumerate(batch):
        b_txt = _format_hunk_lines_for_prompt(list(h.get("base_lines") or []))
        v_txt = _format_hunk_lines_for_prompt(list(h.get("var_lines") or []))
        blocks.append(
            f"[id={idx}]\n"
            f"A（基准版）：\n{b_txt}\n"
            f"B（变体版）：\n{v_txt}"
        )
    user_prompt = (
        f"请批量判别节点对 ({base_node} -> {var_node}) 的以下 {len(batch)} 组差分片段：\n\n"
        + "\n\n---\n\n".join(blocks)
    )
    messages = [
        {"role": "system", "content": DIFF_HUNK_SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]

    last_err: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            resp = _post_chat_completion(cfg, messages, timeout=timeout, max_tokens=2048)
            choices = resp.get("choices") or []
            if not choices:
                raise ValueError(f"Empty choices in magpie response: {resp}")
            content = str((choices[0].get("message") or {}).get("content") or "")
            parsed = _extract_json_object(content)
            items = parsed.get("results")
            if not isinstance(items, list):
                raise ValueError(f"Missing 'results' list in {parsed}")
            by_id: dict[int, bool] = {}
            for item in items:
                if not isinstance(item, dict) or "id" not in item or "same_meaning" not in item:
                    continue
                by_id[int(item["id"])] = bool(item["same_meaning"])
            if len(by_id) < len(batch):
                missing = [i for i in range(len(batch)) if i not in by_id]
                raise ValueError(f"Missing hunk ids {missing} in {parsed}")
            model_used = str(resp.get("model") or cfg["model"])
            out: dict[str, bool] = {}
            for idx, h in enumerate(batch):
                out[str(h["hunk_hash"])] = by_id[idx]
            return out, model_used
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
            last_err = exc
            if attempt < max_retries:
                time.sleep(0.6 * attempt)

    raise RuntimeError(
        f"Batch diff hunk judgment failed for ({base_node}, {var_node}): {last_err}"
    )


def judge_diff_hunks(
    book_id: str,
    base_node: str,
    var_node: str,
    candidate_hunks: list[dict[str, Any]],
    db: StoryGraphDB | Path | str | None = None,
    use_llm: bool = True,
    *,
    batch_size: int = 12,
    model_override: str | None = None,
) -> dict[str, bool]:
    """Batch-judge whether diff hunks between `base_node` and `var_node` are synonymous.

    Returns `{hunk_hash: same_meaning}` where `True` means B is a synonymous
    rewording of A (safe to drop B) and `False` means substantive diff (keep B).
    """
    if not candidate_hunks:
        return {}

    db_obj: StoryGraphDB | None = None
    can_persist = False
    cached: dict[tuple[str, str, str], dict[str, Any]] = {}
    if db is not None:
        db_obj = db if isinstance(db, StoryGraphDB) else StoryGraphDB(db)
        db_obj.init_schema()
        if db_obj.has_book(book_id):
            can_persist = True
            cached = db_obj.load_diff_hunk_judgments(book_id)

    results: dict[str, bool] = {}
    pending_by_hash: dict[str, dict[str, Any]] = {}
    for h in candidate_hunks:
        hhash = str(h.get("hunk_hash") or compute_hunk_hash(
            list(h.get("base_lines") or []), list(h.get("var_lines") or [])
        ))
        ckey = (base_node, var_node, hhash)
        if ckey in cached:
            results[hhash] = bool(cached[ckey]["same_meaning"])
        elif hhash not in pending_by_hash:
            pending_by_hash[hhash] = {
                "hunk_hash": hhash,
                "base_lines": list(h.get("base_lines") or []),
                "var_lines": list(h.get("var_lines") or []),
            }

    if not pending_by_hash:
        return results

    pending = list(pending_by_hash.values())
    cfg = discover_magpie_config(model_override=model_override) if use_llm else None
    new_rows: list[dict[str, Any]] = []

    if cfg is not None:
        step = max(1, min(15, int(batch_size)))
        for start in range(0, len(pending), step):
            chunk = pending[start : start + step]
            try:
                batch_res, model_used = _judge_diff_hunk_batch_with_llm(
                    cfg, base_node, var_node, chunk
                )
                for h in chunk:
                    hhash = h["hunk_hash"]
                    sm = bool(batch_res[hhash])
                    results[hhash] = sm
                    new_rows.append({
                        "base_node": base_node,
                        "var_node": var_node,
                        "hunk_hash": hhash,
                        "same_meaning": sm,
                        "model": model_used,
                    })
            except Exception as exc:
                print(
                    f"[branch_judger] WARN diff-hunk LLM fallback to heuristic for ({base_node}, {var_node}): {exc}",
                    file=sys.stderr,
                )
                for h in chunk:
                    results[h["hunk_hash"]] = heuristic_diff_hunk_same_meaning(
                        h["base_lines"], h["var_lines"]
                    )
    else:
        for h in pending:
            results[h["hunk_hash"]] = heuristic_diff_hunk_same_meaning(
                h["base_lines"], h["var_lines"]
            )

    if can_persist and db_obj is not None and new_rows:
        db_obj.upsert_diff_hunk_judgments(book_id, new_rows)

    return results


def judge_book(
    book: dict[str, Any],
    *,
    db_path: Path | str | None = DEFAULT_DB_PATH,
    use_llm: bool = True,
    refresh: bool = False,
    min_lines: int = 10,
    min_line_sim: float = 0.40,
    min_char_sim: float = 0.45,
    max_workers: int = 4,
    model_override: str | None = None,
    extra_pairs: Iterable[tuple[str, str]] = (),
) -> dict[tuple[str, str], dict[str, Any]]:
    """Return cached + newly judged candidate branch pairs for `book`.

    Keyed by normalized `(min(a, b), max(a, b))`.
    """
    book_id = book["book_id"]
    nodes: dict[str, dict[str, Any]] = book.get("nodes") or {}

    db: StoryGraphDB | None = None
    can_persist = False
    cached: dict[tuple[str, str], dict[str, Any]] = {}
    if db_path is not None:
        db = StoryGraphDB(db_path)
        db.init_schema()
        if db.has_book(book_id):
            can_persist = True
            cached = db.load_branch_judgments(book_id)

    candidates = find_candidate_pairs(
        nodes,
        min_lines=min_lines,
        min_line_sim=min_line_sim,
        min_char_sim=min_char_sim,
        extra_pairs=extra_pairs,
    )

    results = dict(cached)
    pending = [
        c
        for c in candidates
        if refresh or (c["node_a"], c["node_b"]) not in results
    ]

    if not pending:
        return results

    cfg = discover_magpie_config(model_override=model_override) if use_llm else None
    new_llm_rows: list[dict[str, Any]] = []

    if cfg is not None:
        try:
            with ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
                fut_map = {
                    pool.submit(
                        judge_pair_with_llm,
                        cfg,
                        c["node_a"],
                        nodes[c["node_a"]],
                        c["node_b"],
                        nodes[c["node_b"]],
                        c["line_sim"],
                        c["char_sim"],
                    ): c
                    for c in pending
                }
                for fut in as_completed(fut_map):
                    c = fut_map[fut]
                    key = (c["node_a"], c["node_b"])
                    try:
                        j = fut.result()
                        results[key] = j
                        new_llm_rows.append(j)
                    except Exception as exc:
                        print(
                            f"[branch_judger] WARN fallback to heuristic for {key}: {exc}",
                            file=sys.stderr,
                        )
                        results[key] = heuristic_judgment(
                            c["node_a"], c["node_b"], c["line_sim"], c["char_sim"]
                        )
        except Exception as exc:
            print(
                f"[branch_judger] WARN LLM batch failed ({exc}), using heuristic fallback",
                file=sys.stderr,
            )
            for c in pending:
                key = (c["node_a"], c["node_b"])
                if key not in results:
                    results[key] = heuristic_judgment(
                        c["node_a"], c["node_b"], c["line_sim"], c["char_sim"]
                    )
    else:
        for c in pending:
            key = (c["node_a"], c["node_b"])
            results[key] = heuristic_judgment(
                c["node_a"], c["node_b"], c["line_sim"], c["char_sim"]
            )

    if can_persist and db is not None and new_llm_rows:
        db.upsert_branch_judgments(book_id, new_llm_rows)

    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Judge near-duplicate story graph branches via magpie LLM")
    parser.add_argument("book_id", nargs="?", help="Book ID in StoryGraphDB")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="SQLite DB path")
    parser.add_argument("--probe", action="store_true", help="Probe magpie deepseek-flash endpoint and exit")
    parser.add_argument("--model", default=None, help="Override magpie model ID (default: auto-discover deepseek-flash)")
    parser.add_argument("--min-lines", type=int, default=10, help="Minimum text lines per node (default: 10)")
    parser.add_argument("--line-sim", type=float, default=0.40, help="Minimum line_sim threshold")
    parser.add_argument("--char-sim", type=float, default=0.45, help="Minimum char_sim threshold")
    parser.add_argument("--workers", type=int, default=4, help="Concurrent LLM worker count")
    parser.add_argument("--no-llm", action="store_true", help="Offline mode: use cache + heuristic fallback")
    parser.add_argument("--refresh", action="store_true", help="Ignore existing cache and re-judge")
    args = parser.parse_args(argv)

    if args.probe:
        res = probe_magpie(model_override=args.model)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if not args.book_id:
        parser.error("book_id is required unless --probe is specified")

    db = StoryGraphDB(args.db)
    book = db.load_book(args.book_id)
    judgments = judge_book(
        book,
        db_path=args.db,
        use_llm=not args.no_llm,
        refresh=args.refresh,
        min_lines=args.min_lines,
        min_line_sim=args.line_sim,
        min_char_sim=args.char_sim,
        max_workers=args.workers,
        model_override=args.model,
    )
    merge_cnt = sum(1 for v in judgments.values() if v.get("merge_mode") == "merge_diff")
    keep_cnt = sum(1 for v in judgments.values() if v.get("merge_mode") == "keep_separate")
    print(json.dumps({
        "book_id": args.book_id,
        "total_judgments": len(judgments),
        "merge_diff": merge_cnt,
        "keep_separate": keep_cnt,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
