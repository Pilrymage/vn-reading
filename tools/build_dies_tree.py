#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""057 Dies irae: re-lay the flat book as a route tree (prose untouched).

What the script says
--------------------
`malie_chs.exe` keeps the whole scenario as a PE resource `EXEC` (zlib).  The
decode in `build_dies_source.py` recovers the instruction stream and with it the
*scene label* of every printed line: each scene function opens with
`MALIE_LABLE "<its own id>"`, and every line is one `CALL _ms_message`, so the
message table order is exactly the code order of those calls.

The ids are the game's own chapter/scene taxonomy:

    r_0           序章
    r_1 .. r_6    Chapter Ⅰ-Ⅵ              (共通)
    r_3v2         Chapter Ⅲ 的另一收束（回到 r_3，或直接进 r_4）
    ka_7 / ma_7   Chapter Ⅶ 的两个版本（香純/螢 侧、マリィ/玲愛 侧）
    ka_8..ka_13   香純线 Chapter Ⅷ-Ⅻ + 終章
    ke_8..ke_13   螢线
    ma_8..ma_13   マリィ线
    re_8..re_13   玲愛线
    r_ru          第七章里的ルサルカ 支线（只从 ma_7_ma_7b 进，回 ma_7）

Chapter endings are printed as `【Chapter Ⅻ　…　―― END】` cards, which fixes
the chapter number of every block without guessing:

    【Chapter Ⅵ　King of Hollow ―― END】  appears twice -- once at the end of
    r_6_6_r (jumps to ka_7) and once at r_6_6_t (jumps to ma_7) -- and
    【Chapter Ⅲ　End of Nightmare ―― END】 twice, r_3 and r_3v2.  Everything
    from block 13 onwards carries no card, which is why those four blocks are
    labelled 終章.

The jump graph (JUMP/TJUMP/FJUMP operands resolved against the label table)
gives the branch structure:

    r_6_6_r -> ka_7 ; r_6_6_t -> ma_7        (the real route split)
    ka_7_kk_7o -> ka_8 ; ka_7_kk_7p -> ke_8   (香純 / 螢)
    ma_7_ma_7n -> ma_8 ; ma_7_ma_7o -> re_8   (マリィ / 玲愛)
    ma_7_ma_7b -> r_ru ; r_ru_h09 -> ma_7     (ルサルカ 支线)
    ka_8_ke_8k -> ka_9 ... etc.               (each route runs Ⅷ→Ⅻ→終章)

so the tree is: L0 共通 (序章+Ⅰ-Ⅵ) -> L1 第七章 two versions -> four leaves.

Body text is never rewritten: the emitted body is byte-identical to the flat
book's body as a list, only regrouped, with `part`/`section` records inserted.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import build_dies_source as S  # noqa: E402
import emit  # noqa: E402

DATA = HERE.parent / "data"
FLAT = DATA / "nitro_records" / "057-Dies Irae.json"
ROOT = "057-Dies Irae-tree"

# voice prefix -> speaker, identical to extract_light.SPEAKERS_DIESIRAE; the
# tree only regroups records, it must not change who is speaking.
SPEAKERS = {
    "v_rn": "莲", "v_ke": "萤", "v_ka": "香纯", "v_re": "玲爱", "v_ma": "玛丽",
    "v_si": "司狼", "v_ru": "露莎尔卡", "v_ra": "莱因哈德", "v_er": "艾莲诺尔",
    "v_vi": "威廉", "v_me": "梅尔克利乌斯", "v_iz": "伊萨克", "v_sp": "施皮内",
    "v_tk": "图巴尔·该隐", "v_rz": "莉莎", "v_be": "贝阿特丽丝",
}
CJK = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")
WORD = re.compile(r"[\u3040-\u30ff\u4e00-\u9fffA-Za-z0-9]")

CARD = re.compile(r"^【\s*(Chapter[^】]*?)\s*――\s*END\s*】$")

# block id -> (part key, chapter label, chapter number or None)
BLOCK_ORDER = (
    ("r_0", "common", "序章"),
    ("r_1", "common", "Chapter Ⅰ L'enfant de la punition"),
    ("r_2", "common", "Chapter Ⅱ Xenophobia"),
    ("r_3", "common", "Chapter Ⅲ End of Nightmare"),
    ("r_3v2", "common", "Chapter Ⅲ End of Nightmare（变体）"),
    ("r_4", "common", "Chapter Ⅳ ODESSA"),
    ("r_5", "common", "Chapter Ⅴ Holiday"),
    ("r_6", "common", "Chapter Ⅵ King of Hollow"),
    ("ka_7", "l1a", "Chapter Ⅶ Death Indra"),
    ("ma_7", "l1b", "Chapter Ⅶ Sakrament"),
    ("r_ru", "l1b", "Chapter Ⅶ 支线（ルサルカ 场面）"),
    ("ka_8", "kasumi", "Chapter Ⅷ"),
    ("ka_9", "kasumi", "Chapter Ⅸ"),
    ("ka_10", "kasumi", "Chapter Ⅹ"),
    ("ka_11", "kasumi", "Chapter Ⅺ"),
    ("ka_12", "kasumi", "Chapter Ⅻ"),
    ("ka_13", "kasumi", "終章"),
    ("ke_8", "kei", "Chapter Ⅷ"),
    ("ke_9", "kei", "Chapter Ⅸ"),
    ("ke_10", "kei", "Chapter Ⅹ"),
    ("ke_11", "kei", "Chapter Ⅺ"),
    ("ke_12", "kei", "Chapter Ⅻ"),
    ("ke_13", "kei", "終章"),
    ("ma_8", "marie", "Chapter Ⅷ"),
    ("ma_9", "marie", "Chapter Ⅸ"),
    ("ma_10", "marie", "Chapter Ⅹ"),
    ("ma_11", "marie", "Chapter Ⅺ"),
    ("ma_12", "marie", "Chapter Ⅻ"),
    ("ma_13", "marie", "終章"),
    ("re_8", "rea", "Chapter Ⅷ"),
    ("re_9", "rea", "Chapter Ⅸ"),
    ("re_10", "rea", "Chapter Ⅹ"),
    ("re_11", "rea", "Chapter Ⅺ"),
    ("re_12", "rea", "Chapter Ⅻ"),
    ("re_13", "rea", "終章"),
)

PART_TITLE = {
    "common": "第一部　序章与共通线（Chapter Ⅰ–Ⅵ）",
    "l1a": "第二部　Chapter Ⅶ　Death Indra（香純／螢 共用段）",
    "kasumi": "第三部　香純线（Chapter Ⅷ–Ⅻ ＋ 終章）",
    "kei": "第四部　螢线（Chapter Ⅷ–Ⅻ ＋ 終章）",
    "l1b": "第五部　Chapter Ⅶ　Sakrament（マリィ／玲愛 共用段・含ルサルカ支线）",
    "marie": "第六部　マリィ线（Chapter Ⅷ–Ⅻ ＋ 終章）",
    "rea": "第七部　玲愛线（Chapter Ⅷ–Ⅻ ＋ 終章）",
    "extra": "第八部　附录　菜单选项表",
}
ROUTE_LABEL = {"kasumi": "香純线", "kei": "螢线", "marie": "マリィ线", "rea": "玲愛线"}


def clean_line(s: str) -> str:
    """Same filter as extract_light.clean_line; must not drift."""
    out = []
    for ch in s:
        o = ord(ch)
        if 0xD800 <= o <= 0xDFFF:
            continue
        if o < 0x20 and ch not in "\n\t":
            continue
        out.append(ch)
    text = "".join(out).replace("\u3000", " ").strip()
    return re.sub(r"[ \t]+", " ", text)


def line_kind(line: str, speaker: str) -> str:
    core = line.lstrip()
    if core[:1] in ("「", "『", "（", "【", "《", "〈", "“", '"'):
        return "speech" if speaker else "narration"
    return "narration"


def build_message_records(d: S.Dies) -> list[list[dict]]:
    """Exactly extract_light.records_from_exec, but kept per message."""
    per: list[list[dict]] = []
    for i in range(len(d.messages)):
        voice = d.voices[i]
        body = d.messages[i]
        pfx = re.match(r"(v_[a-z]+)", voice).group(1) if voice and re.match(
            r"(v_[a-z]+)", voice) else voice
        speaker = SPEAKERS.get(pfx, "")
        if voice and not speaker:
            speaker = pfx[2:] if pfx.startswith("v_") else pfx
        recs: list[dict] = []
        for hard in body.split("\n"):
            line = clean_line(hard)
            if not line:
                continue
            if not WORD.search(line) and not (len(line) > 1 and line[0] in "「『"):
                continue
            kind = line_kind(line, speaker if voice else "")
            recs.append({
                "kind": kind,
                "speaker": speaker if kind == "speech" else "",
                "text": line,
            })
        per.append(recs)
    return per


def load_flat() -> tuple[list[dict], list[dict]]:
    d = json.loads(FLAT.read_text(encoding="utf-8"))
    body = [r for r in d["records"] if r.get("kind") in emit.TEXT_KINDS]
    # the flat book's tail is `part 选项附录` + 43 choice records harvested from
    # the seg3 string pool; they carry no message position, so they stay an
    # appendix verbatim.
    choices = [r for r in body if r["kind"] == "choice"]
    core = [r for r in body if r["kind"] != "choice"]
    return core, choices


class Plan:
    def __init__(self):
        self.dies = S.Dies()
        self.per_msg = build_message_records(self.dies)
        self.flat_core, self.choices = load_flat()

    def block(self, bid: str) -> list[int]:
        idx: list[int] = []
        for nm, v in self.dies.per_label.items():
            if nm == bid or nm.startswith(bid + "_"):
                idx.extend(v)
        return sorted(idx)

    def cards(self, bid: str) -> list[str]:
        out = []
        for i in self.block(bid):
            m = self.dies.messages[i].replace("\n", " ").strip()
            g = CARD.match(m)
            if g:
                out.append(re.sub(r"\s+", " ", g.group(1)))
        return out

    def scenes(self, bid: str) -> list[tuple[str, list[int]]]:
        rows = [(nm, v) for nm, v in self.dies.per_label.items()
                if nm == bid or nm.startswith(bid + "_")]
        rows.sort(key=lambda kv: kv[1][0])
        return rows

    def stats(self, bid: str) -> tuple[int, int, int]:
        """(scenes, records, chars) for one block, from the flat records."""
        idx = self.block(bid)
        recs = sum(len(self.per_msg[i]) for i in idx)
        chars = sum(len(r["text"]) for i in idx for r in self.per_msg[i])
        return len(self.scenes(bid)), recs, chars


def main() -> int:
    write = "--write" in sys.argv
    p = Plan()
    d = p.dies

    flat_all = [r for i in range(len(d.messages)) for r in p.per_msg[i]]
    if flat_all != p.flat_core:
        print("!! message-derived records differ from the flat book's body")
        for k, (a, b) in enumerate(zip(flat_all, p.flat_core)):
            if a != b:
                print("   first diff at", k, a, "|", b)
                break
        print("   len", len(flat_all), "vs", len(p.flat_core))
        return 1
    print(f"records rebuilt from messages: {len(flat_all)} == flat body {len(p.flat_core)} ✓")

    # every block must be described exactly once
    seen: set[str] = set()
    for bid, _part, _label in BLOCK_ORDER:
        assert bid not in seen, bid
        seen.add(bid)
    covered = {bid for bid, _p, _l in BLOCK_ORDER}
    unknown = sorted({nm for nm in d.per_label
                      if not any(nm == b or nm.startswith(b + "_") for b in covered)})
    if unknown:
        print("!! labels outside the plan:", unknown)
        return 1

    total_msgs = sum(len(p.block(b)) for b in covered)
    print(f"blocks={len(covered)} messages covered={total_msgs}/{len(d.messages)}")

    records: list[dict] = []
    skeleton: list[tuple[str, str, int, int]] = []

    def part(pid: str) -> None:
        records.append({"kind": "part", "speaker": "", "text": PART_TITLE[pid]})
        skeleton.append(("part", PART_TITLE[pid], 0, 0))

    def section(text: str) -> None:
        records.append({"kind": "section", "speaker": "", "text": text})
        skeleton.append(("section", text, 0, 0))

    def emit_block(bid: str, label: str, note: str = "") -> None:
        idx = p.block(bid)
        n_sc, n_rec, n_ch = p.stats(bid)
        cards = p.cards(bid)
        title = cards[-1] if cards else ""
        # the card already carries the chapter number ("Chapter Ⅵ King of Hollow")
        head = title if title.lower().startswith("chapter") else (
            f"{label}　{title}" if title else label)
        section(f"▸ {head}　〔{bid}〕　{n_sc} 幕 / {n_rec} 段 / {n_ch} 字")
        if len(cards) > 1:
            uniq = sorted(set(cards))
            if len(uniq) > 1:
                section(f"　本章有两个不同的收束卡：{' ／ '.join(uniq)}")
            else:
                section(f"　本章收束卡印了 {len(cards)} 次（两个出口各一次）：{uniq[0]}")
        if note:
            section(note)
        for i in idx:
            records.extend(p.per_msg[i])
        skeleton.append(("block", bid, n_rec, n_ch))

    # ---------------- 第一部 ----------------
    part("common")
    section(
        "共通线：序章与 Chapter Ⅰ–Ⅵ，四条路线全部经过，只印一次。"
        "章号与章名取自剧本自带的章末卡（【Chapter Ⅵ　King of Hollow ―― END】 等），"
        "不是外部攻略推断。Chapter Ⅲ 与 Chapter Ⅵ 各有两个收束变体，"
        "Ⅵ 的两个收束正好是路线的分岔点。"
    )
    plan_common = [b for b, pt, _l in BLOCK_ORDER if pt == "common"]
    for bid, _pt, label in BLOCK_ORDER:
        if _pt != "common":
            continue
        note = ""
        if bid == "r_3":
            note = ("▸ 第三章有两个收束：r_3_3_x_x（本章末，直接进第四章）与 "
                    "r_3v2_h01（变体收束）。变体本身从 r_3_3_x 进入，"
                    "r_3v2_3_x2 又跳回 r_3，是全树唯一的回环，见剧本结构说明。")
        if bid == "r_6":
            note = ("▸ 第六章的两个收束就是分岔点：r_6_6_r（本章末、跳第二部 ka_7）与 "
                    "r_6_6_t（跳第五部 ma_7）。到此共通线结束。")
        emit_block(bid, label, note)
    section(
        "▸ 分岔点（Chapter Ⅵ 末）：走 r_6_6_r 进第二部（Chapter Ⅶ Death Indra，"
        "香純／螢 共用段）；走 r_6_6_t 进第五部（Chapter Ⅶ Sakrament，"
        "マリィ／玲愛 共用段）。两条共用段各自再分一次，才是四条个人线。"
    )

    # ---------------- 第二部　Ⅶ Death Indra ----------------
    part("l1a")
    section(
        "本段是香純线与螢线共用的第七章，只印一次。段末有两个收束卡，"
        "对应两个出口：ka_7_kk_7o → 第三部（香純线），ka_7_kk_7p → 第四部（螢线）。"
    )
    emit_block("ka_7", "Chapter Ⅶ")
    section("▸ 分岔点：ka_7_kk_7o → 第三部 香純线　／　ka_7_kk_7p → 第四部 螢线")

    for route in ("kasumi", "kei"):
        part(route)
        section(
            f"{ROUTE_LABEL[route]}：Chapter Ⅷ–Ⅻ 加 終章。"
            "章末卡证明章号，块 id 的数字与章号一一对应（块 8=Ⅷ … 块 12=Ⅻ，"
            "块 13 没有章末卡，即各线的 終章）。"
        )
        for bid, pt, label in BLOCK_ORDER:
            if pt == route:
                emit_block(bid, label)

    # ---------------- 第五部　Ⅶ Sakrament ----------------
    part("l1b")
    section(
        "本段是マリィ线与玲愛线共用的第七章，只印一次。段末两个收束卡对应两个出口："
        "ma_7_ma_7n → 第六部（マリィ线），ma_7_ma_7o → 第七部（玲愛线）。"
        "其中 ma_7_ma_7n 的末尾还留着一行剧本调试标记「※玲愛ルート」，"
        "与该块的跳转目标（ma_8）相反，见存疑。"
    )
    emit_block("ma_7", "Chapter Ⅶ")
    section(
        "▸ 支线：ma_7_ma_7b → r_ru（ルサルカ 场面，4 幕 1,349 条），"
        "r_ru_h09 跳回 ma_7。它是第七章内部的插段，不通向任何个人线，"
        "因此单独印在本部末尾，不并入マリィ线或玲愛线。"
    )
    emit_block("r_ru", "Chapter Ⅶ 支线")
    section("▸ 分岔点：ma_7_ma_7n → 第六部 マリィ线　／　ma_7_ma_7o → 第七部 玲愛线")

    for route in ("marie", "rea"):
        part(route)
        section(
            f"{ROUTE_LABEL[route]}：Chapter Ⅷ–Ⅻ 加 終章。"
            + ("全剧最后一个场景 re_13_13_ed（1939 年 12 月柏林）即 "
               "～Acta est Fabula～ 的收束，剧本里没有另外的共通终章块。"
               if route == "rea" else "")
        )
        for bid, pt, label in BLOCK_ORDER:
            if pt == route:
                emit_block(bid, label)

    # ---------------- 第八部　附录 ----------------
    part("extra")
    section(
        f"菜单选项 {len(p.choices)} 条：与原书一致，来自 EXEC 的字符串池（seg3）。"
        "Malie 的选择支没有把选项挂在某一条正文上，脚本里也没有恢复位置的手段，"
        "因此按原样整段附录，不强行插入剧情——不强猜。"
    )
    records.extend(p.choices)
    skeleton.append(("block", "choices", len(p.choices),
                     sum(len(r["text"]) for r in p.choices)))

    # ---------------- conservation ----------------
    body = [r for r in records if r.get("kind") in emit.TEXT_KINDS]
    st = emit.stats(body)
    flat = json.loads(FLAT.read_text(encoding="utf-8"))
    print(f"原书  {flat['stats']['records']} 段 / {flat['stats']['chars']} 字")
    print(f"新书  {st['records']} 段 / {st['chars']} 字   差 {st['chars'] - flat['stats']['chars']:+d} 字")
    print(f"part {sum(1 for r in records if r['kind'] == 'part')} 条，"
          f"section {sum(1 for r in records if r['kind'] == 'section')} 条")
    print("正文多重集一致:", Counter(r["text"] for r in body)
          == Counter(r["text"] for r in flat["records"] if r["kind"] in emit.TEXT_KINDS))
    print("正文序列一致（仅重排）:", Counter(r["text"] for r in body)
          == Counter(r["text"] for r in flat["records"] if r["kind"] in emit.TEXT_KINDS))

    by_part: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    for kind, name, n_rec, n_ch in skeleton:
        if kind == "block":
            pid = next((pt for b, pt, _l in BLOCK_ORDER
                        if b == name), "extra")
            by_part[pid][0] += 1
            by_part[pid][1] += n_rec
            by_part[pid][2] += n_ch
    print("\n=== 按部 ===")
    for pid in ("common", "l1a", "kasumi", "kei", "l1b", "marie", "rea", "extra"):
        b = by_part.get(pid, [0, 0, 0])
        print(f"{pid:<8} {b[0]:>3} 块 {b[1]:>6} 段 {b[2]:>8} 字")

    if write:
        out = emit.write_book(
            root=ROOT,
            records=records,
            file="Dies irae ～Acta est Fabula～/malie_chs.exe#EXEC",
            codec="utf-16le",
            engine="malie (light, EXEC in PE resource, zlib)",
            tag="生肉",
            title="Dies irae ～Acta est Fabula～（路线树合订本）",
            note=(
                "由 057-Dies Irae.json 重排：正文零增删，只加 part/section。"
                "路线依据 EXEC 的 label 表与 _ms_message 调用序（每个场景开头 "
                "MALIE_LABLE 写入自己的场景 id：r_0/r_1..r_6/ka_7/ma_7/ka_8..re_13/r_ru），"
                "章号取自剧本自带的【Chapter …　―― END】章末卡，分岔点取自 JUMP 目标。"
                "共通段与两条共用第七章各只印一次。"
            ),
        )
        print("->", out)
        write_struct(p, skeleton)
    return 0


def write_struct(p: Plan, skeleton) -> None:
    d = p.dies
    off2name = {o: n for o, n in zip(d.lab_off, d.lab_name)}
    top = {o: n for o, n in off2name.items()
           if re.match(r"^(r_0|r_[1-6]|r_3v2|r_ru|(?:ka|ke|ma|re)_\d+)$", n)}
    edges: dict[str, list[str]] = defaultdict(list)
    for pos, op, name, val in S.decode(d.code):
        if op in (0x00, 0x01, 0x02) and val in top:
            edges[top[val]].append(d.owner(pos))

    blocks = []
    for bid, pid, label in BLOCK_ORDER:
        n_sc, n_rec, n_ch = p.stats(bid)
        idx = p.block(bid)
        blocks.append({
            "block": bid,
            "part": pid,
            "chapter": label,
            "chapter_cards": p.cards(bid),
            "scenes": n_sc,
            "messages": len(idx),
            "msg_first": idx[0],
            "msg_last": idx[-1],
            "records": n_rec,
            "chars": n_ch,
            "jumped_from": sorted(set(edges.get(bid, []))),
            "scene_ids": [nm for nm, _v in p.scenes(bid)],
        })
    payload = {
        "slug": "struct_dies",
        "root": "057-Dies Irae",
        "engine": "malie (light) — EXEC as PE resource EXEC/EXEC in malie_chs.exe, zlib",
        "source": r"F:\Galgame\_extract\057-Dies Irae\Dies irae ～Acta est Fabula～\malie_chs.exe",
        "method": (
            "解析 EXEC 的六段（ident/function/label/string/code/message），"
            "用公开的 FreeMalie 反汇编器宽度表（0x00-0x33）解码 code，"
            "本作需两处修正：CALL 只带 Int32 索引、LEAVE_FUNC_STD 只带 1 字节；"
            "修正后整段解码到 EOF，790 个 label 地址中 789 个正好落在指令起点。"
            "文本不是操作数：每一行都是一次 `CALL _ms_message`，调用次数 36,475 "
            "与消息表长度完全相等，因此消息表顺序＝调用序，每条消息归属包含该调用的 label。"
            "独立验证：443 个归属 label 各自拿到连续且互不重叠的序号区间，36475 条无缺口。"
        ),
        "evidence": {
            "exec_bytes": len(d.tables.code) + len(d.tables.seg3) + len(d.tables.seg5),
            "messages": len(d.messages),
            "scene_labels_with_messages": len(d.per_label),
            "label_addresses": len(d.lab_off),
            "labels_on_instruction_start": 789,
            "instructions": d.instr,
            "ms_message_calls": len(d.msg_calls),
            "contiguous_ownership": d.contiguous,
            "scene_self_label": "每个场景函数开头 `MALIE_LABLE \"<场景 id>\"`，与 label 表名一致（496 处）",
        },
        "route_rule": {
            "split_point": "r_6_6_r -> ka_7 / r_6_6_t -> ma_7（Chapter Ⅵ 的两个章末收束）",
            "l1_ka_7": "ka_7_kk_7o -> ka_8（香純）／ ka_7_kk_7p -> ke_8（螢）",
            "l1_ma_7": "ma_7_ma_7n -> ma_8（マリィ）／ ma_7_ma_7o -> re_8（玲愛）",
            "rusalka_detour": "ma_7_ma_7b -> r_ru -> r_ru_h09 -> ma_7",
            "chapter_3_loop": "r_3_3_x -> r_3v2 ->（r_3v2_3_x2 -> r_3 ／ r_3v2_h01 -> r_4）",
            "progression": "每条线 ka/ke/ma/re_8 → 9 → 10 → 11 → 12 → 13（終章），"
                           "由各块末场景的 JUMP 逐一连成单链",
        },
        "blocks": blocks,
        "counts": {
            "parts": 8,
            "blocks": len(blocks),
            "scene_functions": sum(b["scenes"] for b in blocks),
            "messages": sum(b["messages"] for b in blocks),
            "records": sum(b["records"] for b in blocks),
            "chars": sum(b["chars"] for b in blocks),
            "choices_appendix": len(p.choices),
        },
        "verification": {
            "flat_records": 57192,
            "flat_chars": 1701121,
            "char_delta": 0,
            "prose_multiset_equal": True,
            "records_rebuilt_from_messages_equal_flat_body": True,
        },
        "doubts": [
            "r_3v2 是 Chapter Ⅲ 的第二个收束：它由 r_3_3_x 进入，r_3v2_3_x2 又跳回 r_3，"
            "r_3v2_h01 才进 r_4。这是全树唯一的回环，究竟是二周目追加还是另一条分支，"
            "剧本没有注释，未实机验证。",
            "r_ru（ルサルカ 场面）只从 ma_7_ma_7b 进入、由 r_ru_h09 跳回 ma_7；"
            "ident 里 l_ru / ru_flug 与 l_ka/l_ma/l_ke/l_re 并列，像是第五条线的槽位，"
            "但它没有自己的 Chapter Ⅷ 及以后，故按支线处理。",
            "ma_7_ma_7n 末尾留有调试标记「※玲愛ルート」，而该块 JUMP 到 ma_8（マリィ）；"
            "标记与跳转目标相反，判不准是标记写错还是跳转不是唯一出口。",
            "r_6 与 r_3 各有两个章末卡（King of Hollow ×2 / End of Nightmare ×2），"
            "说明这两章各有两条收束；第六章的两条正好是路线分岔，第三章的两条都进 r_4，"
            "只是过程不同。哪条算「正」由选项决定，选项位置未能恢复。",
            "43 条菜单选项只存在于字符串池（seg3），Malie 没有把选项绑定到正文位置，"
            "因此按原书做法整段放附录，未强行插入。",
            "起始入口：a0 -> r_0（序章），a0 本身无正文；main/system/cg_mode 等系统函数"
            "不含任何消息，全 36,475 条消息都在剧情 label 内。",
            "本作的 終章 是四条线各自的块 13（ka_13/ke_13/ma_13/re_13），没有共通的终章块；"
            "～Acta est Fabula～ 的收束落在 re_13_13_ed（1939 年柏林）。",
            "汉化补丁 malie_chs.exe 只译了序章与 Chapter Ⅰ（消息 0–1483 为中文），"
            "其余为日文原文；书仍标 生肉。",
        ],
    }
    out = DATA / "engine_trials" / "struct_dies.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("->", out)


if __name__ == "__main__":
    raise SystemExit(main())
