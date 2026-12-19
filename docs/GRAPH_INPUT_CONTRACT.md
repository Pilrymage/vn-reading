# StoryGraph Input Contract & Readiness Gate

This document defines the canonical input contract between game-specific StoryGraph importers (`tools/import_*.py` -> `data/story_graphs.sqlite`) and the generic graph compiler (`tools/graph_compile.py`), enforced by `tools/lint_graph.py`.

---

## Readiness Tiers

Every book in `StoryGraphDB` is assigned one of three readiness tiers:

| Tier | Label | Compilation Gate | Meaning |
| :--- | :--- | :--- | :--- |
| **Tier 0** | `Blocked` | **Rejected in all modes** (`tree` and `walkthrough`) | Fatal structural, encoding, condition, or asset-reference defects. Never compile Tier 0 data. |
| **Tier 1** | `Linear / Tree-only` | Allowed in `tree` mode; **blocked in `walkthrough` mode** unless `--allow-incomplete` | Graph is valid and readable as a tree-merged edition, but lacks one or more full-edition requirements (e.g., Event CGs, `scene_sep`, L1 headings, terminals, or route metadata). |
| **Tier 2** | `Walkthrough-ready` | **Allowed in both `tree` and `walkthrough` modes** | Passes all 6 contract dimensions cleanly with zero blocking errors. |

> **Hard Tier 2 Policy (including Linear / Kinetic Novels)**
>
> Both **Event CG mounting** (`>= 1` non-cover CG asset in `assets`, `>= 1` inline `kind="image"` injection in nodes, and `0` broken `asset_id` / missing-file references) **AND** **`— ✦ —` scene separators** (`kind="section", role="scene_sep"`, reasonable density, `0` leading/trailing violations, `0` adjacent-to-`image` violations) are **HARD requirements for Tier 2**.
>
> Setting `config.is_kinetic = True` relaxes only interactive branching requirements (`choice_edges > 0` and `out_deg > 1`). Kinetic/linear novels **still require** `scene_sep` separators, Event CG assets + inline `image` injections, and L1 event headings to reach Tier 2.

---

## The 6 Contract Dimensions

### 1. Text Integrity
- **Tier 0 blockers**:
  - `node_count == 0` or `total_chars == 0`.
  - Replacement character `U+FFFD` (`ufffd_count > 0`) in any book/node title or record field (`text`, `speaker`, `title`, `chapter_title`, `caption`).
  - Disallowed ASCII control characters (`< 0x20` excluding `\n`, `\r`, `\t`, or `0x7F`).
- **Tier 2 blockers (Tier 1 warning)**:
  - Raw untitled hard pagebreaks (`kind="pagebreak"`, `soft` falsy, empty `chapter_title`) inside node records (`raw_untitled_pagebreak_count > 0`). (`graph_compile._clean_node_raw_records` softens/strips them at compile time, so Tier 1 warns while Tier 2 requires clean DB payloads.)
- **Prose Hygiene & Normalization (Importer Contract)**:
  - **Strip non-prose UI / save-menu / mini-game command labels**: Importers must filter engine menu/hotspot/toolbar opcodes, item-use switch-table fragments, save/load/title-menu prompts (e.g., `储存完成。`, `存档完成。`, `储存之后，返回标题菜单。`, `取消`, `储存`, `系统`), and pure system/UI scripts so only genuine story prose, dialogue, and meaningful player-facing choices enter `records`.
  - **Fill default protagonist names inline**: Dynamic protagonist-name opcodes / placeholders (e.g., AI5WIN `0x00 0x11 0x02 0x00 0xff 0x00 0x01` -> canonical given name `拓也`, surname `有马`) must be substituted inline and stitched with surrounding string fragments into a single unbroken `speech`/`narration` record rather than leaving blank gaps or split lines.
  - **Normalize dialogue quotation marks**: Dialogue wrapped in `《…》` (including off-screen/phone/whispered utterances) should be normalized to corner quotes `「…」` without altering genuine embedded term/title highlights inside prose.
- **Optional `config.import_meta` checks** (when present):
  - `parsed_scripts == total_story_scripts`, `unresolved_jumps == 0`, `label_mismatches == 0`.

### 2. Control-Flow Topology (CFG)
- **Tier 0 blockers**:
  - Missing or unknown `entry_node`.
  - Zero reachable nodes from `entry_node` (plus `standalone` entries in `walkthrough_routes` / `parts`).
  - Dangling edge endpoints (`src_node` or `dst_node` not in `nodes`).
- **Tier 2 blockers**:
  - Excessive unreachable nodes (`unreachable_nodes > max(5, int(0.02 * node_count))`; small orphaned dead-script counts `<= 5` and `<= 2%` emit a warning).
  - Interactive branching: `choice_edges > 0` and `any(out_deg > 1)` (both relaxed when `config.is_kinetic = True`).
  - Terminal completeness: `end_true + end_good > 0`.
  - Cycle safety: no **unguarded** cycles (strongly connected components of size `> 1` or self-loops lacking an exit edge or lacking any conditional guard / state effect), unless `loop_mode` is enabled on `config` or a route/part.

### 3. State Semantics
- **Tier 0 blockers**:
  - Any `edge_type="cond"` edge with an empty `condition`, or a non-fallback condition that fails `_eval_condition` or yields zero parsed clauses/variables via `_extract_condition_vars`.
  - Any edge whose `effects` / `effects_json` is not a valid JSON object (`dict`).

### 4. Scene & Event Signals
- **Tier 2 blockers**:
  - `scene_sep_count > 0` (`kind="section", role="scene_sep"`).
  - `0` leading or trailing `scene_sep` records at node boundaries (`recs[0]` or `recs[-1]`).
  - `0` `scene_sep` records immediately adjacent to an inline `kind="image"` record within a node.
  - L1 event heading coverage: `>= 1` recognizable L1 event heading (via `graph_compile._extract_event_heading(node)` or explicit `pagebreak.chapter_title`).
- **Warnings**:
  - Scene separator density (`total_chars / scene_sep_count`) outside `300..8000` chars per separator.

### 5. Visual Assets & Inline CG
- **Tier 0 blockers**:
  - `broken_asset_refs > 0`: any inline `kind="image"` record whose `asset_id` is empty, missing from the `assets` table, or whose `rel_path` file is missing on disk.
- **Tier 2 blockers (HARD)**:
  - `has_cover == True` (at least one `is_cover=1` asset).
  - `cg_asset_count > 0` (at least one non-cover CG asset in `assets`).
  - `inline_cg_count > 0` (at least one `kind="image"` record mounted inside nodes).
  - All registered `assets` files exist on disk (`missing_asset_files == 0`).

### 6. Minimal Route Config
- **Tier 2 blockers**:
  - `walkthrough_routes` exists in `config` (or `is_kinetic` / `parts` is configured).
  - All `entry` / `extra_entries` node IDs referenced by `walkthrough_routes` and `parts` exist in `nodes`.
- **Warnings**:
  - Non-kinetic book has `parts` without explicit `walkthrough_routes` (compiler falls back to `parts` inference).

---

## CLI Usage

```bash
# Lint a single book (detailed 6-dimension report + Tier)
python tools/lint_graph.py 059-Tsukihime

# Lint all books in data/story_graphs.sqlite
python tools/lint_graph.py --all

# Compile with automatic readiness gate (walkthrough enforces Tier 2; tree blocks Tier 0)
python tools/graph_compile.py 059-Tsukihime --mode walkthrough --no-llm

# Bypass Tier 2 gate explicitly for debugging
python tools/graph_compile.py 019-Ever 17 --mode walkthrough --allow-incomplete --no-llm
```
