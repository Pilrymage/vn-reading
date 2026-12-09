#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract & rebuild `092-Swan Song` from Simplified Chinese `patch3.xp3`.

`patch3.xp3` carries all 153 UTF-16LE (with BOM) `.ks` scripts in standard
zlib-compressed segments inside a zlib-compressed XP3 index (`info` flags have
0x80000000 set, but segments are unencrypted standard zlib).

Outputs:
  - `data/nitro_records/092-Swan Song.json`        (flat path order, tag="熟肉")
  - `data/nitro_records/092-Swan Song-story.json`  (幕 → 場 → .ks, tag="熟肉")
"""
from __future__ import annotations

import collections
import re
import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_swan_probe as P  # noqa: E402
import build_swan_story as S  # noqa: E402
import engine_kirikiri as EK  # noqa: E402
import engine_kirikiri_ks as K  # noqa: E402
from emit import TEXT_KINDS, write_book  # noqa: E402

PATCH3 = Path(r"F:\Galgame\_extract_zh\092-Swan Song\SWANSONG\patch3.xp3")
ROOT_FLAT = "092-Swan Song"
ROOT_STORY = "092-Swan Song-story"
COVER = "data/cg_assets/092-Swan Song/cover.jpg"

LINK2_RE = re.compile(r"\[link2\b[^\]]*\](.*?)\[endlink2\]", re.I)
SPEECH_OPEN = ("「", "『", "“")


def read_xp3_ks(xp3_path: Path) -> dict[str, str]:
    """Read all `.ks` files from a standard or zlib-indexed XP3 archive."""
    raw = xp3_path.read_bytes()
    if raw[:11] != EK.SIG:
        raise ValueError(f"Not an XP3 archive: {xp3_path}")
    idx_off = struct.unpack_from("<Q", raw, 11)[0]
    if raw[idx_off : idx_off + 4] == b"File":
        idx_raw = raw[idx_off:]
    else:
        flag = raw[idx_off]
        if flag != 1:
            raise ValueError(f"Unsupported XP3 index flag {flag} in {xp3_path}")
        csize, _usize = struct.unpack_from("<QQ", raw, idx_off + 1)
        idx_raw = zlib.decompress(raw[idx_off + 17 : idx_off + 17 + csize])

    ks_map: dict[str, str] = {}
    pos = 0
    while pos + 12 <= len(idx_raw):
        if idx_raw[pos : pos + 4] != b"File":
            break
        sz = struct.unpack_from("<Q", idx_raw, pos + 4)[0]
        body = idx_raw[pos + 12 : pos + 12 + sz]
        pos += 12 + sz
        while pos < len(idx_raw) and pos % 8 and idx_raw[pos : pos + 4] != b"File":
            pos += 1

        cp = 0
        name = ""
        segs: list[tuple[int, int, int, int]] = []
        while cp + 12 <= len(body):
            tag = body[cp : cp + 4]
            clen = struct.unpack_from("<Q", body, cp + 4)[0]
            cdata = body[cp + 12 : cp + 12 + clen]
            if tag == b"info":
                # Standard XP3 info: flags(4) + orig(8) + arc(8) + name_len(2)
                nlen = struct.unpack_from("<H", cdata, 20)[0]
                name = cdata[22 : 22 + nlen * 2].decode("utf-16-le", "replace").rstrip("\x00")
            elif tag == b"segm":
                for i in range(0, len(cdata), 28):
                    if i + 28 > len(cdata):
                        break
                    fl, off, usz, csz = struct.unpack_from("<IQQQ", cdata, i)
                    segs.append((fl, off, usz, csz))
            cp += 12 + clen

        if name.lower().endswith(".ks"):
            out = bytearray()
            for fl, off, _usz, csz in segs:
                blob = raw[off : off + csz]
                if fl & 7:
                    blob = zlib.decompress(blob)
                out.extend(blob)
            ks_map[name] = EK.decode_script(bytes(out))
    return ks_map


def parse_ks_zh(text: str) -> list[dict]:
    """Parse a Chinese-patched Swan Song `.ks` script into records."""
    out: list[dict] = []
    speaker = ""
    pending = ""
    for line in text.splitlines():
        raw = line.rstrip("\r")
        stripped = raw.strip()
        m_annot = P.ANNOT.match(stripped)
        if m_annot:
            pending = (m_annot.group(1) or m_annot.group(2) or "").strip()
            continue
        m_link = LINK2_RE.search(stripped)
        if m_link:
            choice_txt = K.TAG.sub("", m_link.group(1)).replace("`[", "[").strip()
            if choice_txt:
                out.append({"kind": "choice", "speaker": "", "text": choice_txt})
            pending = ""
            speaker = ""
            continue
        if not stripped or K.COMMENT.match(raw) or K.LABEL.match(raw) or K.MACRO.match(raw):
            continue
        if stripped.startswith(("@", "#", "*", "endfunction", "function")):
            continue
        if stripped.startswith("[") and stripped.endswith("]"):
            if "[p]" in stripped.lower():
                out.append({"kind": "pagebreak", "speaker": "", "text": ""})
            continue

        body = K.TAG.sub("", raw).replace("`[", "[").strip()
        if not body:
            continue
        is_name = (
            len(body) <= 12
            and not re.search(r"[。、！？…．，,.“”「」『』]", body)
            and not body.startswith(("「", "『", "（", "(", "“"))
            and "　" not in body
        )
        if is_name and not speaker:
            speaker = body
            continue

        if body.startswith(SPEECH_OPEN):
            out.append({"kind": "speech", "speaker": pending or speaker, "text": body})
        else:
            out.append({"kind": "narration", "speaker": "", "text": body})
        speaker = ""
        pending = ""
    return [r for r in out if r["kind"] == "pagebreak" or r["text"]]


def main() -> int:
    if not PATCH3.is_file():
        raise SystemExit(f"Missing patch3.xp3: {PATCH3}")

    ks_map = read_xp3_ks(PATCH3)
    print(f"patch3.xp3: {len(ks_map)} .ks scripts")

    story_names = sorted(
        n for n in ks_map if n.lower() not in ("scr.ks", "_first.ks")
    )
    slices: dict[str, list[dict]] = {}
    flat_records: list[dict] = []
    for name in story_names:
        recs = [r for r in parse_ks_zh(ks_map[name]) if r["text"]]
        slices[name] = recs
        flat_records.extend(recs)

    write_book(
        root=ROOT_FLAT,
        records=flat_records,
        file="patch3.xp3 (151 scenario .ks)",
        codec="utf-16le",
        engine="kirikiri",
        tag="熟肉",
        title="Swan Song",
        cover=COVER,
        note="从 patch3.xp3（简体中文汉化补丁）抽取的全部 151 个剧情 .ks（按路径顺序）。",
    )

    rows = P.parse_scr(ks_map["scr.ks"])
    info = {name: {"label": P.scene_label(ks_map[name])} for name in story_names}

    out: list[dict] = []
    used: set[str] = set()

    def emit_file(fname: str) -> tuple[int, int]:
        recs = slices.get(fname, [])
        if not recs:
            return 0, 0
        lab = info[fname]["label"]
        tag = P.time_tag(lab)
        title = f"▸ {fname}"
        if lab:
            title += f"　{lab}"
        if tag and tag not in lab:
            title += f"　〔{tag}〕"
        out.append({"kind": "section", "speaker": "", "text": title})
        out.extend(recs)
        used.add(fname)
        return len(recs), sum(len(r["text"]) for r in recs)

    for key, title in S.ACTS:
        group = [r for r in rows if S.act_of(r) == key]
        if not group:
            continue
        out.append({"kind": "part", "speaker": "", "text": title})
        multi = len(group) > 1
        for r in group:
            files = [f for f in r["files"] if f in slices and f not in used]
            if multi and files:
                out.append(
                    {
                        "kind": "section",
                        "speaker": "",
                        "text": f"◆ {r['act']}　（{S.scene_detail(r, files)}）",
                    }
                )
            for f in files:
                emit_file(f)
            if multi and files:
                out.append({"kind": "pagebreak", "speaker": "", "text": ""})
        out.append({"kind": "pagebreak", "speaker": "", "text": ""})

    root2 = [r for r in rows if r.get("route") == "root2"]
    if root2:
        out.append({"kind": "part", "speaker": "", "text": S.ROOT2_TITLE})
        for r in root2:
            files = [f for f in r["files"] if f in slices and f not in used]
            if not files:
                continue
            out.append(
                {
                    "kind": "section",
                    "speaker": "",
                    "text": f"◆ {r['act']}　（{S.scene_detail(r, files)}）",
                }
            )
            for f in files:
                emit_file(f)
            out.append({"kind": "pagebreak", "speaker": "", "text": ""})

    rest = [f for f in story_names if f not in used and slices[f]]
    if rest:
        out.append({"kind": "part", "speaker": "", "text": "附録　未被剧本主表调用的脚本"})
        out.append(
            {
                "kind": "section",
                "speaker": "",
                "text": "※ scr.ks 没有 `call` 到这些文件，但它们在 patch3.xp3 里且含正文，整段保留。",
            }
        )
        for f in rest:
            emit_file(f)
            out.append({"kind": "pagebreak", "speaker": "", "text": ""})

    new_body = [r for r in out if r["kind"] in TEXT_KINDS]
    assert len(new_body) == len(flat_records), (len(new_body), len(flat_records))
    assert collections.Counter((r["kind"], r["speaker"], r["text"]) for r in new_body) == collections.Counter(
        (r["kind"], r["speaker"], r["text"]) for r in flat_records
    ), "Body multiset mismatch!"

    write_book(
        root=ROOT_STORY,
        records=out,
        file="patch3.xp3 (151 scenario .ks)",
        codec="utf-16le",
        engine="kirikiri",
        tag="熟肉",
        title="Swan Song（幕×場×脚本 重排）",
        cover=COVER,
        note=(
            "简体中文熟肉（patch3.xp3，UTF-16LE）：部=幕（scr.ks 的 ;□PROLOGO / "
            "ATTO PRIMO..QUARTO / Intermezzo / EPILOGO 横幅，第二の道为 *ROOT2 分支），"
            "节=場（[chapter no=N] 块）与单个 .ks 脚本（保留 ;// 分镜注释与 ;//【…】说话人、"
            "[link2] 选项）。未调用脚本放在附録。"
        ),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
