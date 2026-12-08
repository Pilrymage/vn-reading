#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract light / Malie engine EXEC scripts into the shared book contract.

Usage:
    python extract_light.py 057 066          # build both books
    python extract_light.py --probe 057      # only report what was found

Priority title: 057 Dies irae (汉化测试补丁 exe carries a *partially* translated
EXEC: prologue + part of chapter 1 are Chinese, the remainder stays Japanese,
so the book is honestly tagged 生肉 with the Chinese run preserved).
066 Ikabey is fully Chinese (熟肉).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from engine_light_malie import ExecImage, load_exec, message_text, parse_message, split_seg3  # noqa: E402
from emit import write_book  # noqa: E402

EXTRACT = Path(r"F:\Galgame\_extract")

# voice-name prefix -> speaker.  Only prefixes whose role is attested by the
# line content are mapped; the rest fall back to the bare prefix (honest, no
# invention) and are listed in the trial report.
SPEAKERS_DIESIRAE = {
    "v_rn": "莲", "v_ke": "萤", "v_ka": "香纯", "v_re": "玲爱", "v_ma": "玛丽",
    "v_si": "司狼", "v_ru": "露莎尔卡", "v_ra": "莱因哈德", "v_er": "艾莲诺尔",
    "v_vi": "威廉", "v_me": "梅尔克利乌斯", "v_iz": "伊萨克", "v_sp": "施皮内",
    "v_tk": "图巴尔·该隐", "v_rz": "莉莎", "v_be": "贝阿特丽丝",
}
SPEAKERS_IKABEY = {
    "v_vir": "威廉", "v_kru": "卡兹克利·贝", "v_riz": "莉莎", "v_hrg": "赫尔加",
    "v_rin": "莱因哈德", "v_ero": "艾莲诺尔", "v_rsr": "露莎尔卡",
    "v_trf": "托利法", "v_din": "迪娜", "v_mrk": "梅尔克利乌斯",
}
# Prefixes whose voice lines are actually first-person narration in disguise are
# handled by the quote test below, not by this table.

CJK = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")
WORD = re.compile(r"[\u3040-\u30ff\u4e00-\u9fffA-Za-z0-9]")


def clean_line(s: str) -> str:
    """Drop unpaired surrogates and exotic control chars, collapse blanks."""
    out = []
    for ch in s:
        o = ord(ch)
        if 0xD800 <= o <= 0xDFFF:
            continue
        if o < 0x20 and ch not in "\n\t":
            continue
        out.append(ch)
    text = "".join(out).replace("\u3000", " ").strip()
    text = re.sub(r"[ \t]+", " ", text)
    return text


def line_kind(line: str, speaker: str) -> str:
    core = line.lstrip()
    if core[:1] in ("「", "『", "（", "【", "《", "〈", "“", '"'):
        return "speech" if speaker else "narration"
    return "narration"


def records_from_exec(exec_bytes: bytes, speakers: dict[str, str]) -> tuple[list[dict], dict]:
    img = ExecImage(exec_bytes)
    if not img.ok():
        raise ValueError(
            "EXEC parse ended at %d of %d bytes (format mismatch)" % (img._parsed_end, img._total)
        )
    records: list[dict] = []
    unknown: dict[str, int] = {}
    seen_voice = 0
    for i in range(img.message_count()):
        toks = parse_message(img.message_raw(i))
        voice, body = message_text(toks)
        if voice:
            seen_voice += 1
        pfx = re.match(r"(v_[a-z]+)", voice).group(1) if voice and re.match(r"(v_[a-z]+)", voice) else voice
        speaker = speakers.get(pfx, "")
        if voice and not speaker:
            unknown[pfx] = unknown.get(pfx, 0) + 1
            speaker = pfx[2:] if pfx.startswith("v_") else pfx
        for hard in body.split("\n"):
            line = clean_line(hard)
            if not line:
                continue
            if not WORD.search(line) and not (len(line) > 1 and line[0] in "「『"):
                continue
            kind = line_kind(line, speaker if voice else "")
            records.append({"kind": kind, "speaker": speaker if kind == "speech" else "", "text": line})

    # seg3: menu choices and character names.  Choices have no recoverable
    # position in the bytecode stream, so they go into one appendix section.
    choices = []
    for s in split_seg3(img.seg3):
        t = clean_line(s)
        if not t or not CJK.search(t) or t.startswith("<"):
            continue
        if len(t) <= 5:
            continue  # short single names: character labels, not menu text
        choices.append(t)
    if choices:
        records.append({"kind": "part", "speaker": "", "text": "选项附录"})
        for c in choices:
            records.append({"kind": "choice", "speaker": "", "text": c})
    info = {
        "messages": img.message_count(),
        "with_voice": seen_voice,
        "unknown_prefixes": unknown,
        "seg3_strings": len(split_seg3(img.seg3)),
        "choices": len(choices),
        "version": img.version,
    }
    return records, info


def chinese_run(records: list[dict]) -> tuple[int, int]:
    """(chinese line count, total char count) for the body text."""
    zh = 0
    chars = 0
    for r in records:
        if r["kind"] not in ("speech", "narration", "choice", "text"):
            continue
        t = r["text"]
        chars += len(t)
        kana = sum(1 for c in t if "\u3040" <= c <= "\u30ff")
        han = sum(1 for c in t if "\u4e00" <= c <= "\u9fff")
        if han and kana <= han * 0.10:
            zh += 1
    return zh, chars


TITLES = {
    "057": {
        "root": "057-Dies Irae",
        "file": r"Dies irae ～Acta est Fabula～\malie_chs.exe#EXEC",
        "codec": "utf-16le",
        "engine": "malie (light, EXEC in PE resource, zlib)",
        "speakers": SPEAKERS_DIESIRAE,
        "exe": EXTRACT / "057-Dies Irae" / "Dies irae ～Acta est Fabula～" / "malie_chs.exe",
        "note": "汉化测试补丁(malie_chs.exe)仅序章+第一章部分译为中文，其余为日文原文；"
                "按实抽取全部，未翻译处保留日文，整体标生肉。",
    },
    "066": {
        "root": "066-Ikabey",
        "file": r"Dies Irae～Interview with Kaziklu Bey～\data\system\exec.dat",
        "codec": "utf-16le",
        "engine": "malie (light, plaintext EXEC)",
        "speakers": SPEAKERS_IKABEY,
        "exe": EXTRACT / "066-Ikabey" / "Dies Irae～Interview with Kaziklu Bey～" / "data" / "system" / "exec.dat",
        "note": "汉化版 data/system/exec.dat 为完整中文；说话人由语音名前缀映射，未确证前缀保留原前缀。",
    },
}


def build(key: str) -> dict:
    cfg = TITLES[key]
    raw, layer = load_exec(str(cfg["exe"]))
    records, info = records_from_exec(raw, cfg["speakers"])
    zh, chars = chinese_run(records)
    out = write_book(
        root=cfg["root"],
        records=records,
        file=cfg["file"],
        codec=cfg["codec"],
        engine=cfg["engine"],
        note=cfg["note"],
    )
    d = json.loads(out.read_text(encoding="utf-8"))
    print(f"  layer={layer} exec={len(raw)}B {info}")
    print(f"  zh_lines={zh} chars={chars} tag={d['tag']}")
    return {"key": key, "layer": layer, "info": info, "zh": zh, "chars": chars, "tag": d["tag"],
            "stats": d["stats"]}


def main() -> int:
    keys = [a for a in sys.argv[1:] if not a.startswith("-")] or ["057", "066"]
    results = []
    for k in keys:
        print(f"[{k}] {TITLES[k]['root']}")
        try:
            results.append(build(k))
        except Exception as e:  # noqa: BLE001 - report, do not fake a book
            print(f"  FAILED: {type(e).__name__}: {e}")
            results.append({"key": k, "error": f"{type(e).__name__}: {e}"})
    (HERE.parent / "data" / "engine_trials").mkdir(parents=True, exist_ok=True)
    print(json.dumps(results, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
